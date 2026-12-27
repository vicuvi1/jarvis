/* Focus reuses the window's own buttons, provider list and voice state. */
$("focus-growth").addEventListener("click", () => $("growth-button").click());
$("focus-ai").addEventListener("click", () => openSettings("ai"));
$("focus-settings").addEventListener("click", () => openSettings());
$("focus-model").addEventListener("click", () => {
  const choices = [...$("brain").options].map(option => [
    (option.selected ? "✓ " : "") + option.textContent,
    () => { if (!option.selected) chooseBrain(option.value); }
  ]);
  showMenu($("focus-model"), [...choices, null, ["Manage models & keys", () => openSettings("ai")]]);
});

$("show-sidebar").addEventListener("click", () => {
  hideRail(false);
  saveLayout({ rail_hidden: null });
  $("home-button").focus();
});

drawVoiceWave($("voice-wave"));
