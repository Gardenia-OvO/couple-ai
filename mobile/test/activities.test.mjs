import test from "node:test";
import assert from "node:assert/strict";
import { actor, activityLabel, agenda, waitingId } from "../src/activities.js";
import { illustration, scenes } from "../src/scenes.js";

test("两端以同一发起人和确认人绘制等待者，改约不交换形象", () => {
  const plan = { status:"pending", inviter_id:8, proposer_id:8, inviter_style:"flower" };
  assert.equal(actor(plan), 1);
  assert.equal(activityLabel(plan, 8, "对方"), "你发出的邀请");
  assert.equal(activityLabel(plan, 9, "对方"), "对方在等你回应");
  plan.confirmed_by = 9;
  assert.equal(waitingId(plan), 9);
  assert.equal(actor(plan), 0);
  assert.equal(activityLabel(plan, 9, "对方"), "等对方确认");
  plan.confirmed_by = null;
  plan.proposer_id = 9;
  assert.equal(actor(plan), 0);
  plan.inviter_style = "cap";
  assert.equal(actor(plan), 1);
  plan.status = "agreed";
  assert.equal(actor(plan), -1);
  assert.equal(actor(null), -1);
});

test("六个场景各自提供两种等待插画和同框插画", () => {
  assert.equal(Object.keys(scenes).length, 6);
  for (const key of Object.keys(scenes)) {
    const urls = [-1,0,1].map(i => illustration(key, i));
    assert.equal(new Set(urls).size, 3);
    for (const url of urls) assert.match(url, /^data:image\/svg\+xml;charset=UTF-8,%3Csvg/);
  }
});

test("日程合并显示原约定，不提前显示改约或未确认邀请，午夜结束不多算一天", () => {
  const events = [
    {id:1, start:"2027-01-01T23:00", end:"2027-01-02T00:00"},
    {id:2, start:"2027-01-01T23:30", end:"2027-01-02T01:00"},
  ];
  const plans = [
    {id:"p", agreed_at:"2027-01-02T19:30", agreed_place:"旧地点", proposed_at:"2027-01-03T14:00"},
    {id:"q", proposed_at:"2027-01-02T12:00"},
  ];
  const day = agenda(events, plans, "2027-01-02");
  assert.deepEqual(day.map(x => x.time), ["跨日","19:30"]);
  assert.equal(day[1].note,"旧地点");
  assert.deepEqual(agenda(events, plans, "2027-01-03"), []);
});
