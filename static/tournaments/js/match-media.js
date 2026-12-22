(() => {
  for (const section of document.querySelectorAll('[data-match-media]')) {
    const player = section.querySelector('video');
    const cover = section.querySelector('[data-media-cover]');
    const select = section.querySelector('[data-media-select]');
    const feedback = section.querySelector('[role="status"]');

    function showVideo(source, title) {
      for (const other of document.querySelectorAll('[data-match-media] video')) {
        if (other !== player) other.pause();
      }
      feedback.hidden = true;
      player.src = source;
      player.setAttribute('aria-label', title);
      player.hidden = false;
      if (cover) cover.hidden = true;
      player.focus();
      player.play().catch((error) => {
        if (error.name === 'NotSupportedError') feedback.hidden = false;
      });
    }

    section.addEventListener('click', (event) => {
      if (event.target.closest('[data-media-play]') && select) {
        const item = select.selectedOptions[0];
        showVideo(item.value, item.dataset.mediaTitle);
      }
      const clip = event.target.closest('[data-media-source]');
      if (clip) {
        for (const item of section.querySelectorAll('[data-media-source]')) {
          item.setAttribute('aria-pressed', String(item === clip));
        }
        showVideo(clip.dataset.mediaSource, clip.dataset.mediaTitle);
      }
    });
    select?.addEventListener('change', () => {
      player.pause();
      player.removeAttribute('src');
      player.load();
      player.hidden = feedback.hidden = true;
      cover.hidden = false;
    });
    player.addEventListener('error', () => { feedback.hidden = false; });
    player.addEventListener('contextmenu', (event) => event.preventDefault());
  }
})();
