const initials = document.querySelector(".initials");
const preview = document.querySelector("#scene-preview");
const buttons = [...initials.querySelectorAll("button")];
let pinned = null;

function show(button) {
  for (const initial of buttons) {
    initial.setAttribute("aria-expanded", String(initial === button));
  }
  preview.hidden = !button;
  if (!button) {
    delete document.body.dataset.scene;
    return;
  }
  document.body.dataset.scene = button.dataset.scene;
  preview.querySelector("strong").textContent = button.getAttribute("aria-label");
  preview.querySelector("p").textContent = button.dataset.caption;
}

for (const button of buttons) {
  button.addEventListener("pointerenter", event => {
    if (event.pointerType !== "touch") show(button);
  });
  button.addEventListener("focus", () => show(button));
  button.addEventListener("click", () => {
    pinned = pinned === button ? null : button;
    show(pinned);
  });
}
initials.addEventListener("pointerleave", () => {
  show(pinned || initials.querySelector("button:focus-visible"));
});
initials.addEventListener("focusout", event => {
  if (!initials.contains(event.relatedTarget)) {
    pinned = null;
    show(null);
  }
});
document.addEventListener("pointerdown", event => {
  if (!initials.contains(event.target)) {
    pinned = null;
    show(null);
  }
});
document.addEventListener("keydown", event => {
  if (event.key === "Escape") {
    pinned = null;
    show(null);
  }
});
