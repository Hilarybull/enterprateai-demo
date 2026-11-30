import {expect,test} from "vitest";
import {readinessApprovalReply} from "./readinessApprovalReply";

test("approval reply includes the latest pack and relevant actionable recommendations",()=>{
  const card={score:62,pack:{status:"needs_review",message:"Review the saved pack documents."},
    items:[{title:"Cash forecast gap"},{title:"Customer demand evidence missing"}],drafts:[]};
  const reply=readinessApprovalReply({message:"Suggestions approved.",card},"funding");
  expect(reply.content).toContain("62/100");
  expect(reply.content).toContain("Review the saved pack documents.");
  expect(reply.cards).toEqual([card]);
  expect(reply.prompts.map(p=>p.label)).toEqual(["Check my cash flow","Research my customers"]);
  expect(reply.prompts.every(p=>p.prompt)).toBe(true);
});
test("no generic service promotion or new-task execution when no gaps remain",()=>{
  const reply=readinessApprovalReply({card:{score:100,items:[],drafts:[]}},"launch");
  expect(reply.prompts).toEqual([]);
  expect(reply.content).toContain("launch readiness score is now 100/100");
});
