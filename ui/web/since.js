/* The start page's "Since yesterday" card, and goals and habits on My things. The Python side is
   ui/since.py and ui/things.py. */

function renderSince(lines) {
  const today = new Date().toDateString();
  const box = $("since");
  box.hidden = !lines.length || layout.since_seen === today;
  if (box.hidden) return;
  const close = crossButton("Close until tomorrow", () => {
    saveLayout({ since_seen: today });
    box.hidden = true;
  });
  const list = make("ul", "since-lines");
  list.append(...lines.map((line) => {
    const row = make("li", "");
    if (!line.ask) row.append(make("span", "note", line.text));
    else {
      const button = make("button", "link", line.text);
      button.type = "button";
      button.disabled = cannotAsk();
      button.addEventListener("click", ask(line.ask));
      row.append(button);
    }
    return row;
  }));
  const head = make("div", "since-head");
  head.append(make("b", "", "Since yesterday"), close);
  box.replaceChildren(head, list);
}

const HABIT_DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];

function renderGoals(things, shown, none) {
  $("goals-card").hidden = !things.has_goals;
  $("habits-card").hidden = !things.has_habits;
  $("plan-goals").hidden = !(things.goals || []).length;
  fillList($("goals"), shown.goals, none("Say “my goal is…”, or type one here."), (goal) => {
    const text = make("div", "routine-text");
    text.append(make("div", "routine-name", goal.text), make("div", "routine-steps", goal.progress));
    return [text, smallButton("Did a session", () => changeThing("goal", "log", goal.id)),
      deleteButton(`Delete goal ${goal.text}`, () => changeThing("goal", "delete", goal.id))];
  }, (goal) => [["Did a session", () => changeThing("goal", "log", goal.id)], ["Reached it", () => changeThing("goal", "finish", goal.id)]]);
  const now = (new Date().getDay() + 6) % 7;
  fillList($("habits"), shown.habits, none("Small things you want to do regularly. Jarvis counts the streak."), (habit) => {
    const text = make("div", "routine-text");
    text.append(make("div", "routine-name", habit.name), make("div", "routine-steps", habit.progress));
    const days = make("div", "habit-days");
    days.append(...habit.week.map((done, day) => {
      const box = make("button", `habit-day${done ? " done" : ""}`, HABIT_DAYS[day][0]);
      box.type = "button";
      box.disabled = day > now;
      box.setAttribute("aria-pressed", done);
      box.setAttribute("aria-label", `${habit.name}, ${HABIT_DAYS[day]}`);
      box.addEventListener("click", () => changeThing("habit", done ? "untick" : "tick", habit.id, String(now - day)));
      return box;
    }));
    text.append(days);
    return [text, deleteButton(`Delete habit ${habit.name}`, () => changeThing("habit", "delete", habit.id))];
  });
}

for (const [form, input, kind] of [["goal-form", "new-goal", "goal"], ["habit-form", "new-habit", "habit"]]) {
  $(form).addEventListener("submit", (event) => {
    event.preventDefault();
    const text = $(input).value.trim();
    if (!text) return;
    changeThing(kind, "add", null, text);
    $(input).value = "";
  });
}
$("plan-goals").addEventListener("click", () => ask("Plan sessions for my goals in my calendar.")());
