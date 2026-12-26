/* Errors in the window's own code go to Jarvis's problem log (core/problems.py), so they can be
   fixed. Loaded first. At most 30 per start: one that repeats must not fill the log. */
let pageErrorsLeft = 30;

function reportPageError(error, place) {
  if (pageErrorsLeft <= 0) return;
  pageErrorsLeft -= 1;
  const text = error?.stack ? `${error}\n${error.stack}` : String(error);
  try {
    window.pywebview?.api?.page_error?.(text, place)?.catch?.(() => {});
  } catch { /* Jarvis is closing */ }
}

window.addEventListener("error", (event) => {
  const file = (event.filename || "").split("/").pop();
  reportPageError(event.error || event.message, `${file}:${event.lineno}`);
});
window.addEventListener("unhandledrejection", (event) => reportPageError(event.reason, "a promise"));
for (const level of ["warn", "error"]) {
  const usual = console[level].bind(console);
  console[level] = (...said) => {
    usual(...said);
    reportPageError(said.find((one) => one instanceof Error) || said.join(" "), `console.${level}`);
  };
}
