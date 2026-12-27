/* The defect of 0.12.2, put into the page on purpose: a press where Dot is drawn changes nothing about Dot. */
(() => {
  const dot = document.querySelector("#hero .ink-face");
  dot.classList.add = () => {};
  dot.classList.toggle = () => false;
})();
