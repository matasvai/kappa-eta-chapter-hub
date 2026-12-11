import { readProgress } from "../demo/demo-service.mjs";

const filter = document.querySelector("#progress-filter");
const sort = document.querySelector("#progress-sort");
const message = document.querySelector("#progress-message");
const list = document.querySelector("#progress-list");
const template = document.querySelector("#progress-row");
const dateLabel = new Intl.DateTimeFormat("en-US", {
  month: "short",
  day: "numeric",
  timeZone: "UTC",
});
const number = new Intl.NumberFormat("en-US", { maximumFractionDigits: 2 });
const remaining = (member) => Math.max(0, member.goal - member.approved);

function render(records) {
  const term = filter.value.toLocaleLowerCase().trim();
  const matches = records.filter((record) =>
    record.name.toLocaleLowerCase().includes(term),
  );
  matches.sort((a, b) => {
    if (sort.value === "points" && a.approved !== b.approved)
      return b.approved - a.approved;
    if (sort.value === "remaining" && remaining(a) !== remaining(b))
      return remaining(b) - remaining(a);
    return a.name.localeCompare(b.name);
  });
  const children = matches.map((member) => {
    const row = template.content.cloneNode(true);
    row.querySelector(".progress-name").textContent = member.name;
    row.querySelector(".progress-total").textContent =
      `${number.format(member.approved)} approved / ${member.goal} semester goal`;
    row.querySelector(".progress-fill").style.width =
      Math.min(100, (member.approved / member.goal) * 100) + "%";
    row.querySelector(".progress-marker").style.left =
      `calc(${(member.checkpoint / member.goal) * 100}% - 2px)`;
    row.querySelector(".progress-checkpoint").textContent =
      `${member.checkpoint} points by ${dateLabel.format(new Date(member.checkpointDate + "T12:00:00Z"))} · ${remaining(member) ? number.format(remaining(member)) + " points to semester goal" : "Semester goal reached"}`;
    return row;
  });
  list.replaceChildren(...children);
  message.textContent = matches.length
    ? `${matches.length} ${matches.length === 1 ? "member" : "members"}`
    : "No matching members.";
}

try {
  const records = await readProgress();
  render(records);
  filter.addEventListener("input", () => render(records));
  sort.addEventListener("change", () => render(records));
} catch {
  message.textContent =
    "Member goals could not be read from this demo tab. Open a fresh tab to load the sample records.";
}
