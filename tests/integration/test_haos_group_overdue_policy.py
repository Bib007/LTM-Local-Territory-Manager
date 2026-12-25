"""Per-group calendar thresholds in guarded fictional HAOS projections."""
from contextlib import closing
from types import SimpleNamespace
from tempfile import TemporaryDirectory
import unittest
from uuid import uuid4

from portal.content_profile import Denied
from portal.congregation_view_routes import (reviewed_fictional_paper_roster,
                                             reviewed_roster_calendar_months)
from distrikt.app.store import Store


class GroupOverduePolicyTest(unittest.TestCase):
    def test_group_settings_persist_without_widening_access(self):
        with TemporaryDirectory() as work, closing(Store(work)) as store:
            store.mutate('publisher.save', {'name':'TEST-A','group':'TEST-Group-A'})
            store.mutate('publisher.save', {'name':'TEST-B','group':'TEST-Group-B'})
            def change(group,months):
                store.mutate('settings.save', {'portal_group_overdue':{'group':group,'months':months}})
            change('TEST-Group-A',3)
            change('TEST-Group-B',5)
            for args in (('Missing',5),('TEST-Group-A',0),('TEST-Group-A',25),('TEST-Group-A',True)):
                with self.assertRaises(ValueError):
                    change(*args)
            self.assertEqual(store.require('settings','config')['portal_group_overdue_months'],
                             {'TEST-Group-A':3,'TEST-Group-B':5})
            change('TEST-Group-A',4)
            self.assertEqual(store.require('settings','config')['portal_group_overdue_months'],{'TEST-Group-B':5})

    def test_authoritative_cycle_and_config_revision(self):
        group, member, card = (str(uuid4()) for _ in range(3))
        scope = SimpleNamespace(role='group_overseer',group_id=group,publisher_id=member)
        loan = dict(card_id=card,card_number='TEST-1',issued_date='2026-01-01',loan_type='physical')
        start = dict(card_id=card,publisher_id=member,issued_date='2026-01-01',cycle_start='2026-01-31')
        view = dict(projection_version='1.1.0',group_id=group,group_revision=2,as_of='2026-02-28',
                    overdue_policy=dict(rule='calendar_months',months=1,group_revision=2),
                    members=[dict(publisher_id=member,display_name='TEST-A',physical_loans=[loan])],
                    physical_cycles=[start])
        def late(v):
            return reviewed_fictional_paper_roster(v,scope)['members'][0]['loans'][0]['overdue_boolean']
        self.assertFalse(late(view))
        self.assertTrue(late(dict(view,as_of='2026-03-01')))
        for corrupt in (dict(months=0),dict(months=True),dict(group_revision=1),dict(rule='days')):
            with self.assertRaises(Denied):
                late(dict(view,overdue_policy=dict(view['overdue_policy'],**corrupt)))
        with self.assertRaises(Denied):
            late(dict(view,physical_cycles=[]))
        legacy = dict(view,projection_version='1.0.0',overdue_days=1)
        del legacy['overdue_policy']
        self.assertEqual(reviewed_roster_calendar_months(legacy),4)
        self.assertFalse(late(legacy))

    def test_desktop_saved_rules_project_distinct_groups_and_only_paper_members(self):
        """Exercise real saves and issuance, then Desktop-to-Portal roster calculation."""
        from contextlib import nullcontext
        from datetime import datetime, timezone
        import sqlite3
        from unittest.mock import patch
        from distrikt.app.haos_directory_projection import _roster
        from portal.haos_directory_receipts import DirectoryIssuer

        groups = {
            "TEST-NORD": {"group":str(uuid4()),"account":str(uuid4()),"staff":str(uuid4()),
                          "months":2,"number":"TEST-PAPER-1","overdue":True},
            "TEST-SYD": {"group":str(uuid4()),"account":str(uuid4()),"staff":str(uuid4()),
                         "months":5,"number":"TEST-PAPER-2","overdue":False},
        }
        with TemporaryDirectory() as work, closing(sqlite3.connect(":memory:")) as db:
            db.execute("CREATE TABLE people(local_id,group_name,account_id,group_id,publisher_id)")
            with closing(Store(work)) as store:
                for name,item in groups.items():
                    lead=store.mutate("publisher.save",{"name":name+"-LEDER","group":name,
                                                        "group_role":"overseer"})["id"]
                    paper=store.mutate("publisher.save",{"name":name+"-PAPIR","group":name})["id"]
                    card=store.mutate("card.save",{"number":item["number"],"name":name+"-KORT"})["id"]
                    store.mutate("loan.issue",{"card_id":card,"publisher_id":paper,
                                               "date":"2025-10-31","initial":True})
                    store.mutate("settings.save",{"portal_group_overdue":{"group":name,"months":item["months"]}})
                    db.execute("INSERT INTO people VALUES (?,?,?,?,?)",
                               (lead,name,item["account"],item["group"],item["staff"]))
                fenced=store.mutate("card.save",{"number":"TEST-FENCED","name":"TEST-FENCED"})["id"]
                store.mutate("loan.issue",{"card_id":fenced,"publisher_id":paper,
                                           "date":"2025-10-31","initial":True})
            approvals=SimpleNamespace(_open=lambda:nullcontext(db))
            stamp=datetime(2026,1,31,12,tzinfo=timezone.utc)
            with closing(Store(work)) as store, patch("distrikt.app.haos_directory_projection._paper_fence",
                                                     side_effect=lambda _,card:card==fenced):
                for name,item in groups.items():
                    issuer=DirectoryIssuer(item["account"],1,item["group"],3,"group_overseer")
                    exact=_roster(store,approvals,issuer,stamp,7)
                    self.assertEqual(exact["overdue_policy"],{"rule":"calendar_months",
                                                              "months":item["months"],"group_revision":7})
                    scope=SimpleNamespace(role=issuer.role,group_id=issuer.group_id,publisher_id=item["staff"])
                    shown=reviewed_fictional_paper_roster(exact,scope)["members"]
                    self.assertEqual({row["display_name"] for row in shown},{name+"-LEDER",name+"-PAPIR"})
                    loans=[loan for row in shown for loan in row["loans"]]
                    self.assertEqual([(loan["card_number"],loan["overdue_boolean"]) for loan in loans],
                                     [(item["number"],item["overdue"])])
                    wrong=next(g["group"] for g in groups.values() if g["group"]!=item["group"])
                    with self.assertRaises(Denied):
                        reviewed_fictional_paper_roster(exact,SimpleNamespace(
                            role=scope.role, group_id=wrong,publisher_id=scope.publisher_id))
