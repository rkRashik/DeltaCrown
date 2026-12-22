(() => {
  const sections = Array.from(document.querySelectorAll('[data-match-media]'));
  let active = null;

  for (const section of sections) {
    const cover = section.querySelector('[data-media-cover]');
    const stage = section.querySelector('[data-media-stage]');
    const player = stage.querySelector('video');
    const embed = section.querySelector('[data-media-embed]');
    const message = section.querySelector('[data-media-message]');
    const status = section.querySelector('[data-media-status]');
    const retry = section.querySelector('[data-media-retry]');
    const now = section.querySelector('[data-media-now]');
    const current = section.querySelector('[data-media-current]');
    const external = section.querySelector('[data-media-external]');
    const items = section.querySelectorAll('[aria-pressed]');
    let selected = null;
    let timeout;
    let run = 0;

    function feedback(text = '', canRetry = false) {
      clearTimeout(timeout);
      message.hidden = !text;
      status.textContent = text;
      retry.hidden = !canRetry;
    }

    function unload() {
      run++;
      stage.style.removeProperty('aspect-ratio');
      stage.classList.remove('mcp-media__stage--drive');
      if (player.hasAttribute('src')) {
        player.pause();
        player.removeAttribute('src');
        player.load();
      }
      player.hidden = true;
      embed.replaceChildren();
      embed.hidden = true;
      external.hidden = true;
      external.removeAttribute('href');
      feedback();
    }

    function reset() {
      unload();
      selected = null;
      stage.hidden = now.hidden = true;
      if (cover) cover.hidden = false;
      items.forEach((item) => item.setAttribute('aria-pressed', 'false'));
    }

    function fail() {
      const returnFocus = [player, embed.firstElementChild].includes(document.activeElement);
      const youtubeLink = external.getAttribute('href');
      unload();
      if (youtubeLink) {
        external.href = youtubeLink;
        external.hidden = false;
      }
      feedback('This video couldn’t load.', true);
      if (returnFocus) retry.focus();
    }

    function play(button) {
      active?.();
      active = reset;
      selected = button;
      const session = run;
      const { mediaTitle: title, mediaSource: source, mediaYoutube: youtube } = button.dataset;
      items.forEach((item) => {
        const on = item === button || (button === cover && item.dataset.mediaSource === source && item.dataset.mediaYoutube === youtube);
        item.setAttribute('aria-pressed', String(on));
      });
      if (cover) cover.hidden = true;
      stage.hidden = now.hidden = false;
      stage.classList.toggle('mcp-media__stage--youtube', Boolean(youtube));
      stage.classList.toggle('mcp-media__stage--drive', !youtube);
      current.textContent = title;
      feedback('Loading video…');
      timeout = setTimeout(() => { if (session === run) fail(); }, 18000);

      if (youtube) {
        const frame = document.createElement('iframe');
        frame.title = title + ' on YouTube';
        frame.referrerPolicy = 'strict-origin-when-cross-origin';
        frame.allow = 'encrypted-media; picture-in-picture; fullscreen';
        frame.allowFullscreen = true;
        frame.addEventListener('load', () => { if (session === run) feedback(); });
        frame.src = 'https://www.youtube-nocookie.com/embed/' + encodeURIComponent(youtube);
        external.href = 'https://www.youtube.com/watch?v=' + encodeURIComponent(youtube);
        external.hidden = false;
        embed.replaceChildren(frame);
        embed.hidden = false;
        frame.focus();
        return;
      }
      player.setAttribute('aria-label', title);
      player.src = source;
      player.hidden = false;
      player.focus();
      player.play().catch((error) => {
        if (session !== run || error.name === 'AbortError') return;
        if (error.name === 'NotAllowedError') feedback();
        else fail();
      });
    }

    section.addEventListener('click', (event) => {
      const item = event.target.closest('[data-media-source]');
      if (item) play(item);
      if (event.target.closest('[data-media-retry]') && selected) play(selected);
    });
    player.addEventListener('playing', () => feedback());
    player.addEventListener('loadedmetadata', () => {
      if (!player.hidden && player.videoWidth > 0 && player.videoHeight > 0) {
        stage.style.aspectRatio = `${player.videoWidth} / ${player.videoHeight}`;
      }
    });
    player.addEventListener('canplay', () => feedback());
    player.addEventListener('waiting', () => {
      if (!player.hidden && !player.paused) {
        feedback('Buffering video…');
        const session = run;
        timeout = setTimeout(() => { if (session === run) fail(); }, 18000);
      }
    });
    player.addEventListener('error', () => { if (!player.hidden) fail(); });
    player.addEventListener('contextmenu', (event) => event.preventDefault());
  }
})();
