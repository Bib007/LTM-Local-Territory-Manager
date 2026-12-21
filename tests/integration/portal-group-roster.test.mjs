import assert from "node:assert/strict";
import test from "node:test";
import {groupRoster} from "../../portal/frontend/group-roster.mjs";

const loan = (id, number, type, overdue) => ({
    row_ref: id, card_number: number, loan_type: type, age_days: overdue ? 101 : 16,
    overdue_boolean: overdue, address: "deliberately omitted",
});
const member = (id, name, loans) => ({row_ref: id, display_name: name, loans, phone: "omitted"});
const roster = [
    member(1, "Åse Test", [loan(1, "Kort 10", "physical", true), loan(2, "Kort 2", "digital", false)]),
    member(2, "Ørn Test", []),
];

test("roster keeps verified group totals and minimizes display data", () => {
    const view = groupRoster(roster);
    assert.deepEqual(view.counts, {members: 2, physical: 1, digital: 1, overdue: 1});
    const ase = view.rows.find(row => row.name === "Åse Test");
    assert.deepEqual(ase.loans.map(l => l.number), ["Kort 2", "Kort 10"]);
    assert.deepEqual(ase.loans[1], {number:"Kort 10", type:"physical", ageDays:101, overdue:true});
    assert.ok(!JSON.stringify(view).includes("omitted"));
});

test("Danish names, card numbers and status filters can be combined", () => {
    assert.equal(groupRoster(roster, {query:" A\u030ase ",filter:"digital"}).rows[0].loans[0].number,"Kort 2");
    assert.equal(groupRoster(roster, {query:"10",filter:"overdue",language:"en"}).rows[0].name,"Åse Test");
    assert.equal(groupRoster(roster, {filter:"no-loans"}).rows[0].name,"Ørn Test");
    assert.equal(groupRoster(roster, {query:"10",filter:"digital"}).status,"no-results");
});

test("missing and duplicate data do not turn into zeros or partial results", () => {
    assert.deepEqual(groupRoster(null), {status:"unavailable"});
    assert.equal(groupRoster([]).status,"empty");
    assert.deepEqual(groupRoster([roster[0],member(3,"Test Extraneous",[roster[0].loans[0]])]),
        {status:"unavailable"});
    assert.deepEqual(groupRoster([roster[0],roster[0]]), {status:"unavailable"});
});

test("durable identifiers cannot substitute for response-local references", () => {
    const {row_ref, ...row} = roster[0];
    assert.deepEqual(groupRoster([{...row, publisher_id: "old-id"}]), {status:"unavailable"});
    assert.deepEqual(groupRoster([{...roster[0], row_ref: 0}]), {status:"unavailable"});
    assert.deepEqual(groupRoster([{...roster[0], loans:[{...row.loans[0], row_ref:"1"}]}]),
        {status:"unavailable"});
});
