function settingTargets() {
  const found = [];
  for (const box of document.querySelectorAll("#settings [data-tab] :is(.setting, .row)")) {
    found.push({ node: box, title: box.querySelector(".setting-title").textContent, words: box.textContent });
  }
  return found;
}

function findSettings() {
  return settingTargets();
}
