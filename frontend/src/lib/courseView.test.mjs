import assert from "node:assert/strict";
import test from "node:test";
import {
  chatPrefillHref,
  courseNeedsOrganizing,
  courseProgress,
  discussCoursePrompt,
  groupCourseModules,
  nextCourseItem,
  sessionForModule,
} from "./courseView.ts";

const item = (id, extra = {}) => ({ id, list_id: "c1", media_type: "movie", title: `Title ${id}`, position: 0, note: "", rating_key: `rk-${id}`, ...extra });

test("consecutive items with one module title group together", () => {
  const modules = groupCourseModules([
    item("a", { group_title: "Origins", group_subtitle: "Where it starts", watch_state: "watched" }),
    item("b", { group_title: "Origins" }),
    item("c", { group_title: "Later years" }),
  ]);
  assert.deepEqual(modules.map((m) => [m.title, m.items.length, m.watched, m.startIndex]), [
    ["Origins", 2, 1, 0],
    ["Later years", 1, 0, 2],
  ]);
  assert.equal(modules[0].subtitle, "Where it starts");
});

test("an ungrouped course is one module with no title", () => {
  const modules = groupCourseModules([item("a"), item("b")]);
  assert.equal(modules.length, 1);
  assert.equal(modules[0].title, "");
});

test("progress and next: server pick first, else in progress, else first unwatched", () => {
  const items = [item("a", { watch_state: "watched" }), item("b"), item("c", { watch_state: "in_progress", view_offset_ms: 60000 })];
  assert.deepEqual(courseProgress({}, items), { watched: 1, total: 3, pct: 33 });
  assert.equal(nextCourseItem({ next_item_id: "b" }, items).id, "b");
  assert.equal(nextCourseItem({}, items).id, "c");
  assert.equal(nextCourseItem({}, [item("a", { watch_state: "watched" }), item("b")]).id, "b");
  assert.equal(nextCourseItem({}, [item("a", { in_library: false })]), null);
});

test("organizing is offered only when there are no modules and no notes", () => {
  assert.equal(courseNeedsOrganizing([item("a")]), true);
  assert.equal(courseNeedsOrganizing([item("a", { note: "Why it matters" })]), false);
  assert.equal(courseNeedsOrganizing([item("a", { group_title: "One" })]), false);
  assert.equal(courseNeedsOrganizing([]), false);
});

test("a module finds its syllabus session by its first title", () => {
  const [module] = groupCourseModules([item("a", { group_title: "One" }), item("b", { group_title: "One" })]);
  assert.equal(sessionForModule(module, [{ id: "s2", item_ids: ["x"] }, { id: "s1", item_ids: ["a", "b"] }]).id, "s1");
  assert.equal(sessionForModule(module, []), null);
});

test("Discuss carries the course, the module and the note", () => {
  const prompt = discussCoursePrompt({ name: "Example Course" }, item("a", { year: 1999, group_title: "Origins", note: "Watch the *framing*." }));
  assert.match(prompt, /"Example Course"/);
  assert.match(prompt, /Title a \(1999\)/);
  assert.match(prompt, /module "Origins"/);
  assert.match(prompt, /Watch the \*framing\*/);
  assert.equal(chatPrefillHref("a b"), "/chat?prefill=a%20b");
});
