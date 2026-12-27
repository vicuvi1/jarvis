function settingTargets() {
  const found = [];
  for (const box of document.querySelectorAll("#settings [data-tab] :is(.setting, .row)")) {
    found.push({ node: box, title: box.querySelector(".setting-title").textContent, words: box.textContent });
  }
  for (const action of document.querySelectorAll("#settings [data-find]")) {
    found.push({ node: action, title: action.textContent, words: action.dataset.find });
  }
  return found;
}

function findSettings() {
  return settingTargets();
}
