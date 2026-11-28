(() => {
  const page = document.querySelector("[data-impact-page]");
  if (!page) return;

  for (const gallery of page.querySelectorAll("[data-impact-gallery]")) {
    const figures = Array.from(gallery.querySelectorAll("[data-impact-figure]"));
    const controls = gallery.querySelector("[data-impact-controls]");
    if (figures.length < 2 || !controls) continue;

    const count = controls.querySelector("[data-figure-count]");
    let current = 0;
    function showFigure(index) {
      current = (index + figures.length) % figures.length;
      figures.forEach((figure, i) => { figure.hidden = i !== current; });
      count.textContent = `${current + 1} of ${figures.length}`;
    }

    for (const button of controls.querySelectorAll("[data-figure-step]")) {
      button.addEventListener("click", () => {
        showFigure(current + Number(button.dataset.figureStep));
      });
    }
    gallery.classList.add("is-impact-carousel");
    showFigure(0);
    controls.hidden = false;
  }

  function revealLinkedEvidence() {
    const target = document.getElementById(window.location.hash.slice(1));
    const details = target?.closest(".impact-details");
    if (!details || !page.contains(details)) return;
    details.open = true;
    target.scrollIntoView();
  }

  revealLinkedEvidence();
  window.addEventListener("hashchange", revealLinkedEvidence);
})();
