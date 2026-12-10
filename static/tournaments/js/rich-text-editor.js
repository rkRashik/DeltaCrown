/* Shared tournament editor. The server validates and sanitizes stored content. */
(() => {
  'use strict';

  const commands = [
    ['bold', 'Bold'], ['italic', 'Italic'], ['underline', 'Underline'],
    ['formatBlock', 'Paragraph', 'p'], ['formatBlock', 'Heading', 'h3'],
    ['insertUnorderedList', 'Bullet list'], ['insertOrderedList', 'Numbered list'],
    ['createLink', 'Link'], ['formatBlock', 'Quote', 'blockquote'],
    ['insertHorizontalRule', 'Divider'], ['removeFormat', 'Clear inline formatting'],
    ['undo', 'Undo'], ['redo', 'Redo'],
  ];
  const pasteTags = new Set([
    'P', 'DIV', 'BR', 'B', 'STRONG', 'I', 'EM', 'U', 'S', 'H1', 'H2', 'H3',
    'H4', 'H5', 'H6', 'UL', 'OL', 'LI', 'A', 'BLOCKQUOTE', 'HR', 'PRE', 'CODE',
    'TABLE', 'THEAD', 'TBODY', 'TR', 'TH', 'TD', 'SUB', 'SUP',
  ]);

  function safeLink(value) {
    try {
      const link = new URL(value, document.baseURI);
      return ['http:', 'https:', 'mailto:'].includes(link.protocol) ? link.href : '';
    } catch {
      return '';
    }
  }

  function pasteHTML(html) {
    const template = document.createElement('template');
    template.innerHTML = html;
    for (const node of template.content.querySelectorAll('script, style, iframe, object, template')) {
      node.remove();
    }
    for (const node of template.content.querySelectorAll('*')) {
      const href = node.tagName === 'A' && node.getAttribute('href');
      const start = node.tagName === 'OL' && node.getAttribute('start');
      // Preserve the common inline styles used by word processors and browsers.
      const style = node.style;
      let content = [...node.childNodes];
      for (const [enabled, tag] of [
        [style?.fontWeight === 'bold' || Number(style?.fontWeight) >= 600, 'strong'],
        [style?.fontStyle === 'italic', 'em'],
        [style?.textDecorationLine.includes('underline'), 'u'],
      ]) {
        if (!enabled) continue;
        const wrapper = document.createElement(tag);
        wrapper.append(...content);
        content = [wrapper];
      }
      node.replaceChildren(...content);
      if (!pasteTags.has(node.tagName)) {
        node.replaceWith(...node.childNodes);
        continue;
      }
      for (const attr of [...node.attributes]) node.removeAttribute(attr.name);
      if (href && safeLink(href)) node.setAttribute('href', href);
      if (start && /^\d+$/.test(start)) node.setAttribute('start', start);
    }
    return template.innerHTML;
  }

  function mount(input, editor, toolbar, label) {
    let range;
    let lastHTML = editor.innerHTML;
    editor.setAttribute('role', 'textbox');
    editor.setAttribute('aria-multiline', 'true');
    editor.setAttribute('aria-label', label);
    toolbar.setAttribute('role', 'group');
    toolbar.setAttribute('aria-label', label + ' formatting');
    editor.classList.add('tournament-prose');
    toolbar.classList.add('tournament-editor-toolbar');
    const feedback = document.createElement('p');
    feedback.className = 'tournament-editor-feedback';
    feedback.setAttribute('role', 'status');
    editor.after(feedback);

    function updateEmpty() {
      editor.dataset.empty = String(!editor.textContent.trim() && !editor.querySelector('hr, img'));
    }

    function sync() {
      updateEmpty();
      if (editor.innerHTML === lastHTML) return;
      lastHTML = editor.innerHTML;
      input.value = editor.dataset.empty === 'true' ? '' : (
        /^<[a-z]/i.test(lastHTML) ? lastHTML : '<div>' + lastHTML + '</div>'
      );
      input.dispatchEvent(new Event('input', { bubbles: true }));
    }

    function rememberSelection() {
      const selection = window.getSelection();
      if (selection.rangeCount && editor.contains(selection.getRangeAt(0).commonAncestorContainer)) {
        range = selection.getRangeAt(0).cloneRange();
      }
    }

    function restoreSelection() {
      editor.focus();
      const selection = window.getSelection();
      if (range && editor.contains(range.commonAncestorContainer)) {
        selection.removeAllRanges();
        selection.addRange(range);
      }
    }

    for (const [command, name, argument] of commands) {
      const button = document.createElement('button');
      button.type = 'button';
      button.textContent = name;
      button.dataset.command = command;
      button.addEventListener('mousedown', event => event.preventDefault());
      button.addEventListener('click', () => {
        rememberSelection();
        feedback.textContent = '';
        let value = argument;
        if (command === 'createLink') {
          const url = window.prompt('Enter a link URL');
          if (!url) return;
          value = safeLink(url);
          if (!value) {
            feedback.textContent = 'Enter a valid website or email link.';
            return;
          }
        }
        restoreSelection();
        if (command === 'createLink' && window.getSelection().isCollapsed) {
          const link = document.createElement('a');
          link.href = value;
          link.textContent = value;
          document.execCommand('insertHTML', false, link.outerHTML);
        } else {
          document.execCommand(command, false, value);
        }
        rememberSelection();
        sync();
      });
      toolbar.append(button);
    }
    editor.addEventListener('focusout', rememberSelection);
    editor.addEventListener('input', sync);
    editor.addEventListener('paste', event => {
      if (!event.clipboardData) return;
      event.preventDefault();
      const html = event.clipboardData.getData('text/html');
      const text = event.clipboardData.getData('text/plain');
      const formatted = html && pasteHTML(html);
      if (formatted) document.execCommand('insertHTML', false, formatted);
      else if (text) document.execCommand('insertText', false, text);
      sync();
    });
    updateEmpty();

    return {
      getData: () => input.value,
      setData(source, html) {
        input.value = source || '';
        if (typeof html === 'string') editor.innerHTML = html;
        else editor.innerText = input.value;
        lastHTML = editor.innerHTML;
        range = null;
        updateEmpty();
      },
    };
  }

  window.TournamentRichText = { mount };
})();
