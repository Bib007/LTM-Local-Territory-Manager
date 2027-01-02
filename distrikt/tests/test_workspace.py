import sys,tempfile,time,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'app'))
from store import Store
from portable import snapshot,Restores
from sharing import fingerprint


class WorkspaceTests(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory();self.s=Store(self.temp.name)
 def tearDown(self):self.s.close();self.temp.cleanup()
 def card(self,number='1'):
  return self.s.mutate('card.save',{'number':number,'temporary':True})['id']
 def geo_card(self,number='1',offset=0):
  records=[{'entity':'address','id':number+'a'+str(i),'road':'Fiktiv vej '+number,'number':str(i),'postcode':'9999','lng':10+offset+i*.001,'lat':55+i*.001,'count':1} for i in range(1,5)]
  self.s.mutate('geo.import',{'records':records,'source':'DAR / Datafordeleren','label':'Fiktiv test'})
  c=self.s.mutate('geo.assign',{'number':number,'address_ids':[a['id'] for a in records]})['id'];return c,records
 def test_general_notes_tasks_and_private_activity(self):
  n=self.s.mutate('note.save',{'text':'Fiktiv generel opgave','task':True})['id']
  self.assertIsNone(self.s.get('notes',n)['card_id'])
  self.s.mutate('note.resolve',{'id':n,'resolved':True});self.assertTrue(self.s.get('notes',n)['resolved'])
  self.assertEqual(len(self.s.state()['notes']),1);self.assertTrue(self.s.activity());self.assertNotIn('Fiktiv generel',str(self.s.activity()))
 def test_note_to_task_keeps_text(self):
  c=self.card();n=self.s.mutate('note.save',{'card_id':c,'text':'Fiktiv note'})['id']
  self.s.mutate('note.task',{'id':n});self.assertTrue(self.s.get('notes',n)['task'])
 def test_cross_tab_revision_rejection_is_paused_until_profiles(self):
  rev=self.s.revision;c=self.card()
  self.s.mutate('card.save',{'id':c,'number':'99','temporary':True,'_revision':rev})
  self.assertEqual(self.s.get('cards',c)['number'],'99')
 def test_undo_folder_then_redo_not_available(self):
  c=self.card();self.s.mutate('folder.set',{'ids':[c],'in_folder':True});self.assertTrue(self.s.state()['undo_available'])
  self.s.mutate('workflow.undo',{});self.assertFalse(self.s.get('cards',c)['in_folder']);self.assertFalse(self.s.state()['undo_available'])
 def test_undo_loan_finish_restores_loan_completion_and_note(self):
  c=self.card();p=self.s.mutate('publisher.save',{'name':'Fiktiv person'})['id'];l=self.s.mutate('loan.issue',{'card_id':c,'publisher_id':p,'initial':True,'date':'2026-01-01'})['id']
  self.s.mutate('loan.finish',{'id':l,'complete':True,'date':'2026-02-01','note':'Fiktiv rettelse'})
  self.s.mutate('workflow.undo',{});self.assertIsNone(self.s.get('loans',l)['returned']);self.assertEqual(self.s.all('completions'),[]);self.assertEqual(self.s.state()['notes'],[])
 def test_undo_expires_and_does_not_store_ib_values_in_activity(self):
  c=self.card();self.s.mutate('ib.save',{'card_id':c,'road':'PRIVATE_STREET','number':'PRIVATE_NUMBER','date':'2026-01-01'})
  self.assertNotIn('PRIVATE',str(self.s.activity()));self.s._undo['until']=time.monotonic()-1
  with self.assertRaises(ValueError):self.s.mutate('workflow.undo',{})
 def test_saved_filters_persist_and_do_not_become_areas(self):
  self.s.mutate('filter.save',{'name':'Landkort','view':{'page':'Distrikter','kind':'Land','status':'Kort i kassen'}})
  self.assertEqual(self.s.state()['areas'],[]);self.assertEqual(self.s.state()['settings']['saved_views'][0]['name'],'Landkort')
 def test_geo_cache_reused_and_invalidated(self):
  c,records=self.geo_card();one=self.s.geo_state();two=self.s.geo_state();self.assertIs(one,two)
  # Color is not an input to geo_state: keep the geographic snapshot.
  self.s.mutate('card.color',{'card_id':c,'map_color':'#112233'});self.assertIs(one,self.s.geo_state())
 def test_new_changed_retired_addresses_need_review(self):
  c,records=self.geo_card();changed=dict(records[0],lng=10.9);new=dict(records[0],id='new-one',number='99');r=[changed,records[1],records[2],new]
  self.s.mutate('geo.import',{'records':r,'source':'DAR / Datafordeleren','label':'Opdatering','complete_road':{'road':records[0]['road'],'postcode':'9999'},'review_changes':True})
  changes=self.s.geo_state()['changes'];self.assertEqual({a['kind'] for a in changes},{'new','changed','retired'})
  self.assertNotEqual(self.s.get('geo',records[0]['id'])['lng'],10.9);self.assertIsNone(self.s.get('geo','new-one'));self.assertFalse(self.s.get('geo',records[3]['id']).get('retired',False))
  item=next(a for a in changes if a['kind']=='changed');self.s.mutate('address.change.review',{'id':item['id'],'decision':'accept','expected':item['review_token']})
  self.assertEqual(self.s.get('geo',records[0]['id'])['lng'],10.9);self.assertNotEqual(self.s.get('cards',c)['geo_addresses'][0]['lng'],10.9)
 def test_address_review_is_bound_to_the_displayed_proposal(self):
  card,records=self.geo_card()
  original=records[0]
  self.s.mutate('geo.manual',{'id':'manual:fictional','road':'Fiktiv sidevej','number':'4',
                              'postcode':'9999','lng':10,'lat':55})
  manual=self.s.require('geo','manual:fictional')
  self.s.mutate('ib.save',{'card_id':card,'road':original['road'],'number':'1','date':'2026-01-01'})
  self.s.mutate('completion.record',{'card_id':card,'date':'2026-01-02'})
  before={module:self.s.all(module) for module in ('cards','ib','completions','loans')}
  def propose(lng):
   self.s.mutate('geo.import',{'records':[dict(original,lng=lng)],'source':'DAR / Datafordeleren',
                               'label':'Fiktiv opdatering','review_changes':True})
   return self.s.geo_state()['changes'][0]
  first=propose(10.2)
  next_change=propose(10.3)
  self.assertNotEqual(first['review_token'],next_change['review_token'])
  self.assertEqual(next_change['review_token'],propose(10.3)['review_token'])
  for decision in ('accept','reject'):
   with self.subTest(decision=decision):
    with self.assertRaisesRegex(ValueError,'Adressen er ændret'):
     self.s.mutate('address.change.review',{'id':first['id'],'decision':decision,'expected':first['review_token']})
    self.assertEqual(self.s.geo_state()['changes'][0]['review_token'],next_change['review_token'])
    self.assertEqual(self.s.get('geo',original['id'])['lng'],original['lng'])
  self.s.mutate('address.change.review',{'id':next_change['id'],'decision':'accept','expected':next_change['review_token']})
  self.assertEqual(self.s.get('geo',original['id'])['lng'],10.3)
  self.assertEqual({module:self.s.all(module) for module in before},before)
  self.assertEqual(self.s.require('geo','manual:fictional'),manual)

 def test_matching_source_clears_a_reverted_address_proposal(self):
  _,records=self.geo_card()
  original=records[0]
  def review(record):
   self.s.mutate('geo.import',{'records':[record],'source':'DAR / Datafordeleren',
                               'label':'Fiktiv opdatering','review_changes':True})
  review(dict(original,lng=10.2))
  self.assertEqual(len(self.s.geo_state()['changes']),1)
  review(original)
  self.assertEqual(self.s.geo_state()['changes'],[])
  self.assertEqual(self.s.get('geo',original['id'])['lng'],original['lng'])
 def test_split_requires_preview_confirmation_and_preserves_ib_and_history(self):
  c,records=self.geo_card();self.s.mutate('completion.record',{'card_id':c,'date':'2026-01-01'});self.s.mutate('ib.save',{'card_id':c,'address_id':records[0]['id'],'date':'2026-01-01'})
  payload={'mode':'split','ids':[c],'number':'2','address_ids':[records[0]['id'],records[1]['id']]};p=self.s.mutate('card.restructure.preview',payload)
  with self.assertRaises(ValueError):self.s.mutate('card.restructure.apply',dict(payload,expected=p['expected'],confirm='yes'))
  new=self.s.mutate('card.restructure.apply',dict(payload,expected=p['expected'],confirm='ÆNDR KORT'))['id']
  self.assertEqual(len(self.s.get('cards',c)['address_ids']),2);self.assertEqual(self.s.all('ib')[0]['card_id'],new);self.assertEqual({e['card_id'] for e in self.s.all('completions')},{c,new});self.assertEqual(self.s.get('cards',new)['last_completed'],'2026-01-01')
 def test_split_copies_dates_without_loans_notes_or_historical_visit_counts(self):
  c,records=self.geo_card()
  self.s.mutate('completion.record',{'card_id':c,'date':'2026-01-01','note':'Fiktiv note'})
  self.s.mutate('loan.issue',{'card_id':c,'publisher_name':'Fiktiv person','initial':True,'date':'2026-01-02'})
  loan=self.s.active_loan(c)
  self.s.mutate('loan.finish',{'id':loan['id'],'date':'2026-01-03','complete':True})
  before=sorted(self.s.all('completions'),key=lambda e:e['date'])
  draft={'mode':'split','ids':[c],'number':'2','retained_number':'3','address_ids':[a['id'] for a in records[:2]]}
  preview=self.s.mutate('card.restructure.preview',draft)
  self.assertEqual(preview['retained_number'],'3')
  with self.assertRaises(ValueError):
   self.s.mutate('card.restructure.apply',dict(draft,retained_number='4',expected=preview['expected'],confirm='ÆNDR KORT'))
  self.assertEqual(sorted(self.s.all('completions'),key=lambda e:e['date']),before)
  ident=self.s.mutate('card.restructure.apply',dict(draft,expected=preview['expected'],confirm='ÆNDR KORT'))['id']
  self.assertEqual(self.s.get('cards',c)['number'],'3')
  copied=sorted((e for e in self.s.all('completions') if e['card_id']==ident),key=lambda e:e['date'])
  self.assertEqual([e['date'] for e in copied],[e['date'] for e in before])
  self.assertTrue(all(e['source']=='split-history' and e['loan_id'] is None and e['assigned'] is None and e['visits']==0 and e['visits_unknown'] for e in copied))
  self.assertEqual(self.s.get('cards',ident)['last_completed'],before[-1]['date'])
  self.assertEqual(sorted((e for e in self.s.all('completions') if e['card_id']==c),key=lambda e:e['date']),before)
  self.assertTrue(all(l['card_id']==c for l in self.s.all('loans')))
  self.assertFalse(any(n.get('completion_id') and n['card_id']==ident for n in self.s.all('notes')))
  self.s.mutate('workflow.undo',{'expected_revision':self.s.revision})
  self.assertEqual(sorted(self.s.all('completions'),key=lambda e:e['date']),before)
  self.assertEqual(self.s.get('cards',c)['number'],preview['numbers'][0])
 def test_split_plan_without_number_cannot_be_applied(self):
  c,records=self.geo_card()
  draft={'mode':'split','ids':[c],'address_ids':[a['id'] for a in records[:2]],'plan_only':True}
  before=self.s.get('cards',c)
  preview=self.s.mutate('card.restructure.preview',draft)
  self.assertEqual(preview['number'],'')
  self.assertNotIn('expected',preview)
  self.assertEqual(len(preview['polygons']),2)
  with self.assertRaises(ValueError):self.s.mutate('card.restructure.apply',dict(draft,confirm='ÆNDR KORT'))
  self.assertEqual(self.s.get('cards',c),before)
  # The HTTP preview round-trip serializes the tuple of rings as a JSON list.
  polygons=list(preview['polygons'])
  final=dict(draft,plan_only=False,number='2',edited_polygons=polygons)
  checked=self.s.mutate('card.restructure.preview',final)
  self.assertTrue(checked['expected'])
  self.assertEqual(checked['polygons'],polygons)
  self.assertEqual(len(self.s.all('cards')),1)
 def test_split_editor_opens_with_alternative_and_unlinked_ib(self):
  c,records=self.geo_card()
  self.s.mutate('ib.save',{'card_id':c,'road':'Fiktiv vej','number':'1','date':'2026-01-01'})
  draft={'mode':'split','ids':[c],'address_ids':[records[0]['id'],records[2]['id']],'plan_only':True}
  before=self.s.get('cards',c)
  preview=self.s.mutate('card.restructure.preview',draft)
  self.assertEqual(len(preview['polygons']),2)
  self.assertTrue(preview['plan_warnings'])
  self.assertTrue(any('IB-adresser kan ikke placeres' in message for message in preview['plan_blockers']))
  self.assertNotIn('expected',preview)
  self.assertEqual(before,self.s.get('cards',c))
  with self.assertRaises(ValueError):self.s.mutate('card.restructure.preview',dict(draft,plan_only=False,number='2',address_ids=preview['address_ids'],edited_polygons=preview['polygons']))
  self.assertEqual(len(self.s.all('cards')),1)
 def test_split_shared_boundary_and_card_settings(self):
  from territory_partition import overlaps,area
  c,records=self.geo_card()
  original=self.s.get('cards',c)['geo_polygon']
  payload={'mode':'split','ids':[c],'number':'2','address_ids':[a['id'] for a in records[:2]],'kind':'Land','internal_number':'T002','internal_name':'Fiktivt internt navn','map_color':'#123456','planned':True}
  preview=self.s.mutate('card.restructure.preview',payload)
  self.assertFalse(overlaps(*preview['polygons']))
  self.assertAlmostEqual(sum(abs(area(p)) for p in preview['polygons']),abs(area(original)),places=8)
  with self.assertRaises(ValueError):self.s.mutate('card.restructure.apply',dict(payload,kind='By',expected=preview['expected'],confirm='ÆNDR KORT'))
  new=self.s.mutate('card.restructure.apply',dict(payload,expected=preview['expected'],confirm='ÆNDR KORT'))['id']
  result=self.s.get('cards',new)
  self.assertEqual(result['kind'],'Land');self.assertEqual(result['internal_number'],'T002');self.assertEqual(result['map_color'],'#123456');self.assertTrue(result['planned'])
  self.assertEqual(result['geo_polygon'],preview['polygons'][0])
  self.assertEqual(self.s.get('cards',c)['geo_polygon'],preview['polygons'][1])
  for ident in (c,new):
   updated=self.s.get('cards',ident)
   self.assertTrue(updated['front_revision'] and updated['back_revision'])
  self.assertFalse(any(n.get('task') for n in self.s.all('notes')))
 def test_manual_split_preview_exact_membership_and_stale_line(self):
  from territory_partition import overlaps
  c,records=self.geo_card()
  payload={'mode':'split','ids':[c],'number':'2','address_ids':[a['id'] for a in records[:2]],'split_line':{'angle':0,'position':500}}
  before=self.s.get('cards',c)
  preview=self.s.mutate('card.restructure.preview',payload)
  self.assertEqual(preview['split_basis']['kind'],'manual')
  self.assertFalse(overlaps(*preview['polygons']))
  self.assertEqual(self.s.get('cards',c),before)
  for change in ({'address_ids':[records[0]['id']]},{'split_line':{'angle':0,'position':501}},{'split_line':{'angle':True,'position':500}}):
   with self.assertRaises(ValueError):self.s.mutate('card.restructure.apply',dict(payload,expected=preview['expected'],confirm='ÆNDR KORT',**change))
  new=self.s.mutate('card.restructure.apply',dict(payload,expected=preview['expected'],confirm='ÆNDR KORT'))['id']
  self.assertEqual(self.s.get('cards',new)['geo_polygon'],preview['polygons'][0])
 def test_multi_split_exact_count_with_uneven_house_weights(self):
  from territory_partition import partition
  records=[{'entity':'address','id':'quota'+str(i),'road':'Fiktiv vej','number':str(i),'postcode':'9999','lng':10+i*.001,'lat':55,'count':weight} for i,weight in enumerate([8,1,1])]
  self.s.mutate('geo.import',{'records':records,'source':'Fictional local test','label':'Fiktive adresser'})
  c=self.s.mutate('geo.assign',{'number':'1','address_ids':[a['id'] for a in records]})['id']
  before=self.s.get('cards',c)
  self.assertNotEqual(len(partition(before['geo_polygon'],before['geo_addresses'],10/3)),3)
  payload={'mode':'multi_split','ids':[c],'new_cards':[{'number':'2'},{'number':'3'}]}
  preview=self.s.mutate('card.restructure.preview',payload)
  self.assertEqual(len(preview['parts']),3)
  self.assertEqual(sorted(p['visits'] for p in preview['parts']),[1,1,8])
  self.assertEqual(self.s.get('cards',c),before)
  final=dict(payload,edited_polygons=[p['polygon'] for p in preview['parts']])
  checked=self.s.mutate('card.restructure.preview',final)
  self.assertEqual(checked['parts'],preview['parts'])
  self.s.mutate('card.restructure.apply',dict(final,expected=checked['expected'],confirm='ÆNDR KORT'))
  self.assertEqual(len(self.s.all('cards')),3)
  self.assertEqual(sorted(a for card in self.s.all('cards') for a in card['address_ids']),sorted(a['id'] for a in records))
 def test_multi_split_extended_count_is_bounded_and_stays_read_only(self):
  records=[{'entity':'address','id':'quota-large'+str(i),'road':'Fiktiv vej','number':str(i),'postcode':'9999','lng':10+i*.001,'lat':55,'count':1} for i in range(20)]
  self.s.mutate('geo.import',{'records':records,'source':'Fictional local test','label':'Fiktive adresser'})
  c=self.s.mutate('geo.assign',{'number':'1','address_ids':[a['id'] for a in records]})['id']
  for count in (9,20):
   payload={'mode':'multi_split','ids':[c],'new_cards':[{} for _ in range(count-1)],'plan_only':True}
   planned=self.s.mutate('card.restructure.preview',payload)
   self.assertEqual(len(planned['parts']),count)
   self.assertEqual(sorted(a for part in planned['parts'] for a in part['address_ids']),sorted(a['id'] for a in records))
   with self.assertRaises(ValueError):self.s.mutate('card.restructure.apply',dict(payload,plan_only=False,expected=planned['expected'],confirm='ÆNDR KORT'))
  for count in (2,21):
   with self.assertRaisesRegex(ValueError,'3–20'):
    self.s.mutate('card.restructure.preview',{'mode':'multi_split','ids':[c],'new_cards':[{} for _ in range(count-1)],'plan_only':True})
  self.assertEqual(len(self.s.all('cards')),1)
 def test_multi_split_atomic_preview_history_and_exact_addresses(self):
  from territory_partition import overlaps
  records=[{'entity':'address','id':'multi'+str(i),'road':'Fiktiv vej','number':str(i),'postcode':'9999','lng':10+i*.001,'lat':55,'count':1} for i in range(9)]
  self.s.mutate('geo.import',{'records':records,'source':'Fictional local test','label':'Fiktive adresser'})
  c=self.s.mutate('geo.assign',{'number':'1','address_ids':[a['id'] for a in records]})['id']
  self.s.mutate('completion.record',{'card_id':c,'date':'2026-01-01'})
  self.s.mutate('ib.save',{'card_id':c,'address_id':records[-1]['id'],'date':'2026-01-01'})
  text_ib=self.s.mutate('ib.save',{'card_id':c,'road':records[1]['road'],'number':records[1]['number'],'date':'2026-01-01'})['id']
  text_before=self.s.get('ib',text_ib)
  with self.assertRaises(ValueError):
   self.s.mutate('card.restructure.preview',{'mode':'multi_split','ids':[c],'new_cards':[{} for _ in range(19)],'plan_only':True})
  for count in (3,8):
   unnamed={'mode':'multi_split','ids':[c],'new_cards':[{} for _ in range(count-1)],'plan_only':True}
   planned=self.s.mutate('card.restructure.preview',unnamed)
   self.assertEqual(len(planned['parts']),count)
   self.assertTrue(all(not p['number'] for p in planned['parts'][1:]))
   for draft in (unnamed,dict(unnamed,plan_only=False)):
    with self.assertRaises(ValueError):self.s.mutate('card.restructure.apply',dict(draft,expected=planned['expected'],confirm='ÆNDR KORT'))
   self.assertEqual(len(self.s.all('cards')),1)
  payload={'mode':'multi_split','ids':[c],'retained_number':'4','new_cards':[{'number':'2','kind':'Land'},{'number':'3','internal_number':'T003'}]}
  before=self.s.get('cards',c)
  preview=self.s.mutate('card.restructure.preview',payload)
  self.assertEqual(len(preview['parts']),3)
  self.assertEqual(sorted(a for part in preview['parts'] for a in part['address_ids']),sorted(a['id'] for a in records))
  self.assertFalse(any(overlaps(p['polygon'],q['polygon']) for i,p in enumerate(preview['parts']) for q in preview['parts'][:i]))
  self.assertEqual(self.s.get('cards',c),before)
  with self.assertRaises(ValueError):self.s.mutate('card.restructure.apply',dict(payload,expected=preview['expected'],confirm='wrong'))
  self.assertEqual(len(self.s.all('cards')),1)
  result=self.s.mutate('card.restructure.apply',dict(payload,expected=preview['expected'],confirm='ÆNDR KORT'))
  self.assertEqual(len(result['ids']),2);self.assertEqual(len(self.s.all('cards')),3)
  self.assertTrue(all(c['front_revision'] and c['back_revision'] for c in self.s.all('cards')))
  self.assertFalse(any(n.get('task') for n in self.s.all('notes')))
  self.assertEqual({e['card_id'] for e in self.s.all('completions')},{c,*result['ids']})
  self.assertTrue(all(self.s.get('cards',i)['last_completed']=='2026-01-01' for i in result['ids']))
  for part in preview['parts']:
   row=next(card for card in self.s.all('cards') if card['number']==part['number'])
   self.assertEqual(row['geo_polygon'],part['polygon'])
   self.assertEqual(sorted(row['address_ids']),part['address_ids'])
  linked=next(i for i in self.s.all('ib') if i.get('address_id')==records[-1]['id'])
  self.assertIn(records[-1]['id'],self.s.get('cards',linked['card_id'])['address_ids'])
  text_after=self.s.get('ib',text_ib)
  self.assertIn(records[1]['id'],self.s.get('cards',text_after['card_id'])['address_ids'])
  self.assertEqual(text_after,dict(text_before,card_id=text_after['card_id']))
  self.s.mutate('workflow.undo',{'expected_revision':self.s.revision})
  self.assertEqual(self.s.all('cards'),[before])
  self.assertTrue(all(i['card_id']==c for i in self.s.all('ib')))
  self.assertEqual(self.s.get('ib',text_ib),text_before)
  self.assertEqual(self.s.all('completions')[0]['card_id'],c)
 def test_edited_split_reassigns_and_undo_restores_every_record(self):
  from territory_partition import overlaps
  c,records=self.geo_card()
  self.s.mutate('completion.record',{'card_id':c,'date':'2026-01-01'})
  self.s.mutate('ib.save',{'card_id':c,'address_id':records[0]['id'],'date':'2026-01-01'})
  n=self.s.mutate('note.save',{'card_id':c,'text':'Fiktiv note'})['id']
  before={module:sorted((r for r in self.s.all(module) if r.get('entity')!='activity'),key=lambda r:r['id']) for module in ('cards','ib','notes','completions')}
  payload={'mode':'split','ids':[c],'number':'2','address_ids':[a['id'] for a in records[:2]]}
  initial=self.s.mutate('card.restructure.preview',payload)
  # Reversing the proposed regions changes which geographical part keeps history.
  edited=dict(payload,edited_polygons=list(reversed(initial['polygons'])))
  preview=self.s.mutate('card.restructure.preview',edited)
  self.assertEqual(preview['address_ids'],sorted(a['id'] for a in records[2:]))
  self.assertFalse(overlaps(*preview['polygons']))
  new=self.s.mutate('card.restructure.apply',dict(edited,expected=preview['expected'],confirm='ÆNDR KORT'))['id']
  self.assertEqual(self.s.get('cards',new)['address_ids'],[a['id'] for a in records[2:]])
  self.assertEqual({e['card_id'] for e in self.s.all('completions')},{c,new})
  self.assertEqual(self.s.get('notes',n)['card_id'],c)
  self.assertTrue(self.s.state()['undo_available'])
  self.s.mutate('workflow.undo',{'expected_revision':self.s.revision})
  self.assertEqual({module:sorted((r for r in self.s.all(module) if r.get('entity')!='activity'),key=lambda r:r['id']) for module in before},before)
  self.assertFalse(self.s.state()['undo_available'])
 def test_split_interleaved_addresses_rejected_without_writes(self):
  c,r=self.geo_card()
  before=self.s.get('cards',c)
  with self.assertRaises(ValueError):self.s.mutate('card.restructure.preview',{'mode':'split','ids':[c],'number':'2','address_ids':[r[0]['id'],r[2]['id']]})
  self.assertEqual(self.s.get('cards',c),before);self.assertEqual(len(self.s.all('cards')),1)
 def test_split_refuses_unlinked_ib(self):
  c,r=self.geo_card();self.s.mutate('ib.save',{'card_id':c,'road':'Fiktiv vej','number':'1','date':'2026-01-01'})
  with self.assertRaisesRegex(ValueError,'IB-adresser kan ikke placeres'):self.s.mutate('card.restructure.preview',{'mode':'split','ids':[c],'number':'2','address_ids':[r[0]['id']]})
 def test_split_moves_exact_text_ib_without_rewriting(self):
  c,r=self.geo_card()
  ident=self.s.mutate('ib.save',{'card_id':c,'road':r[0]['road'],'number':r[0]['number'],'date':'2026-01-01'})['id']
  before=self.s.get('ib',ident)
  draft={'mode':'split','ids':[c],'address_ids':[a['id'] for a in r[:2]]}
  plan=self.s.mutate('card.restructure.preview',dict(draft,plan_only=True))
  self.assertFalse(plan['plan_blockers'])
  self.assertEqual(self.s.get('ib',ident),before)
  final=dict(draft,number='2')
  preview=self.s.mutate('card.restructure.preview',final)
  new=self.s.mutate('card.restructure.apply',dict(final,expected=preview['expected'],confirm='ÆNDR KORT'))['id']
  self.assertEqual(self.s.get('ib',ident),dict(before,card_id=new))
  self.s.mutate('workflow.undo',{'expected_revision':self.s.revision})
  self.assertEqual(self.s.get('ib',ident),before)
 def test_split_ib_same_house_and_ambiguous_postcodes(self):
  from ib_address_suggestions import split_ib_matches,split_ib_owners
  members=[{'id':'one','road':'Fiktiv vej','number':'1','postcode':'9999','floor':'1','door':'tv'},
           {'id':'two','road':'Fiktiv vej','number':'1','postcode':'9999','floor':'2','door':'th'},
           {'id':'three','road':'Fiktiv vej','number':'1','postcode':'8888'}]
  item={'id':'ib','card_id':'c','road':'Fiktiv vej','number':'1'}
  matches,unresolved=split_ib_matches([item],'c',members)
  self.assertFalse(unresolved);self.assertEqual(matches,{'ib':['one','three','two']})
  with self.assertRaises(ValueError):split_ib_owners(matches,{'one':0,'two':0,'three':1})
  matches,unresolved=split_ib_matches([dict(item,postcode='9999')],'c',members)
  self.assertFalse(unresolved);self.assertEqual(split_ib_owners(matches,{'one':1,'two':1,'three':0}),{'ib':1})
  matches,unresolved=split_ib_matches([dict(item,number='1, 2. th',postcode='9999')],'c',members)
  self.assertEqual(matches,{'ib':['one','two']})
  self.assertFalse(unresolved)
  self.assertEqual(split_ib_owners(matches,{'one':1,'two':1,'three':0}),{'ib':1})
  matches,unresolved=split_ib_matches([dict(item,number='1, 3. tv',postcode='9999')],'c',members)
  self.assertEqual(matches,{'ib':['one','two']})
  self.assertFalse(unresolved)
  matches,unresolved=split_ib_matches([dict(item,number='1A',postcode='9999')],'c',members)
  self.assertEqual(matches,{})
  self.assertEqual(unresolved,['ib'])
 def test_merge_archives_sources_without_stealing_history(self):
  a,ra=self.geo_card('1');b,rb=self.geo_card('2',.02);self.s.mutate('completion.record',{'card_id':a,'date':'2026-01-01'})
  oldfp=fingerprint(self.s,self.s.get('cards',a));data={'mode':'merge','ids':[a,b],'number':'3'};p=self.s.mutate('card.restructure.preview',data)
  new=self.s.mutate('card.restructure.apply',dict(data,expected=p['expected'],confirm='ÆNDR KORT'))['id'];state=self.s.state()
  self.assertEqual([c['id'] for c in state['cards']],[new]);self.assertEqual(len(state['archived_cards']),2);self.assertNotEqual(oldfp,fingerprint(self.s,self.s.get('cards',a)))
  self.assertEqual(len(self.s.get('cards',new)['address_ids']),8);self.assertEqual(self.s.all('completions')[0]['card_id'],a)
  self.assertEqual(self.s.geo_state()['status'][ra[0]['id']]['card_id'],new)
 def test_restructure_refuses_outstanding_loans(self):
  c,r=self.geo_card();self.s.mutate('loan.issue',{'card_id':c,'publisher_name':'Fiktiv','date':'2026-01-01','initial':True})
  with self.assertRaisesRegex(ValueError,'Aflever'):self.s.mutate('card.restructure.preview',{'mode':'split','ids':[c],'number':'2','address_ids':[r[0]['id']]})
 def test_general_notes_activity_and_filters_backup_restore(self):
  self.s.mutate('note.save',{'text':'Fiktiv generel opgave','task':True});data=snapshot(self.s,'1.10.0');restore=Restores(self.s,'1.10.0');p=restore.preview(data);restore.apply(p['token']);self.assertEqual(len(self.s.state()['notes']),1);self.assertTrue(self.s.activity())
 def test_note_changes_keep_geographic_cache_but_reject_updates_clear_it(self):
  c,r=self.geo_card();one=self.s.geo_state();self.s.mutate('note.save',{'text':'Generel note'});self.assertIs(one,self.s.geo_state())
  self.s.mutate('geo.import',{'records':[dict(r[0],lng=10.9)],'label':'Opdatering','source':'DAR / Datafordeleren','review_changes':True});self.assertEqual(len(self.s.geo_state()['changes']),1)
  change=self.s.geo_state()['changes'][0]
  self.s.mutate('address.change.review',{'id':change['id'],'decision':'reject','expected':change['review_token']});self.assertEqual(self.s.geo_state()['changes'],[])
 def test_original_s13_has_standalone_completion_and_archived_history(self):
  from pdf_export import allocation_rows
  c=self.card();self.s.mutate('completion.record',{'card_id':c,'date':'2026-10-01'});state=self.s.state();rows=allocation_rows(state,2027)
  self.assertEqual(rows[0]['allocations'][0],{'person':'','assigned':None,'completed':'2026-10-01'})
  state['archived_cards']=state['cards'];state['cards']=[];self.assertEqual(allocation_rows(state,2027),rows)
