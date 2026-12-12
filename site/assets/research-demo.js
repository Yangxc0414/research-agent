/* Local, read-only stage explorer. Native details remain usable without JS. */
(() => {
  "use strict";
  const root = document.querySelector(".ra-flow-shell");
  if (!root) return;
  const cards = [...root.querySelectorAll(".six-stage-card[data-stage]")];
  const buttons = [...root.querySelectorAll("[data-stage-select]")];
  const prev = root.querySelector("[data-stage-prev]");
  const next = root.querySelector("[data-stage-next]");
  const counter = root.querySelector("[data-stage-counter]");
  if (cards.length !== 6 || buttons.length !== cards.length || !prev || !next || !counter ||
      cards.some((card, index) => card.dataset.stage !== buttons[index].dataset.stageSelect)) return;
  let active = 0;
  function select(index, focus = false) {
    if (index < 0 || index >= cards.length) return;
    active = index;
    cards.forEach((card, i) => {
      card.hidden = i !== active;
      card.open = i === active;
      const summary = card.querySelector("summary");
      if (summary) summary.tabIndex = -1;
      buttons[i].setAttribute("aria-pressed", String(i === active));
    });
    prev.disabled = active === 0;
    next.disabled = active === cards.length - 1;
    counter.textContent = "阶段 " + (active + 1) + " / " + cards.length;
    if (focus) buttons[active].focus();
  }
  buttons.forEach((button, i) => button.addEventListener("click", () => select(i)));
  prev.addEventListener("click", () => select(active - 1, true));
  next.addEventListener("click", () => select(active + 1, true));
  root.querySelector(".ra-stage-nav").addEventListener("keydown", (event) => {
    const index = buttons.indexOf(event.target);
    if (index < 0) return;
    const target = {ArrowRight: index + 1, ArrowLeft: index - 1, Home: 0, End: cards.length - 1}[event.key];
    if (target === undefined) return;
    event.preventDefault();
    select(Math.max(0, Math.min(cards.length - 1, target)), true);
  });
  select(0);
  root.classList.add("is-enhanced");
})();
