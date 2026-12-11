function closeFullscreenEditor(shell) {
  if (!shell) return;
  shell.classList.remove('is-fullscreen');
  const toggle = shell.querySelector('[data-fullscreen-toggle]');
  if (toggle) {
    toggle.setAttribute('aria-pressed', 'false');
    toggle.querySelector('[data-fullscreen-label]').textContent = '⛶ 全屏编辑';
  }
  document.body.classList.toggle('editor-fullscreen-open', Boolean(document.querySelector('.editor-shell.is-fullscreen')));
}

document.addEventListener('click', event => {
  const toggle = event.target.closest('[data-fullscreen-toggle]');
  if (!toggle) return;
  const shell = toggle.closest('[data-editor-shell]');
  const open = !shell.classList.contains('is-fullscreen');
  shell.classList.toggle('is-fullscreen', open);
  toggle.setAttribute('aria-pressed', String(open));
  toggle.querySelector('[data-fullscreen-label]').textContent = open ? '⤢ 退出全屏' : '⛶ 全屏编辑';
  document.body.classList.toggle('editor-fullscreen-open', open);
  if (open) shell.querySelector('.source-editor').focus();
});

document.addEventListener('keydown', event => {
  const fullscreen = document.querySelector('.editor-shell.is-fullscreen');
  if (event.key === 'Escape' && fullscreen) {
    closeFullscreenEditor(fullscreen);
    return;
  }
  const editor = event.target.closest('.source-editor');
  if (!editor) return;
  if ((event.ctrlKey || event.metaKey) && event.key === 'Enter') {
    event.preventDefault();
    editor.form.requestSubmit();
    return;
  }
  if (event.key === 'Tab') {
    event.preventDefault();
    const start = editor.selectionStart;
    const end = editor.selectionEnd;
    const selected = editor.value.slice(start, end);
    if (event.shiftKey) {
      if (start === end) {
        const lineStart = editor.value.lastIndexOf('\n', Math.max(0, start - 1)) + 1;
        const lineEndIndex = editor.value.indexOf('\n', start);
        const lineEnd = lineEndIndex === -1 ? editor.value.length : lineEndIndex;
        const line = editor.value.slice(lineStart, lineEnd);
        const dedented = line.startsWith('    ') ? line.slice(4) : line.startsWith('\t') ? line.slice(1) : line;
        const cursor = Math.max(lineStart, start - (line.length - dedented.length));
        editor.setRangeText(dedented, lineStart, lineEnd, 'preserve');
        editor.setSelectionRange(cursor, cursor);
        return;
      }
      const lineStart = editor.value.lastIndexOf('\n', Math.max(0, start - 1)) + 1;
      const lineEndIndex = editor.value.indexOf('\n', end);
      const lineEnd = lineEndIndex === -1 ? editor.value.length : lineEndIndex;
      const block = editor.value.slice(lineStart, lineEnd);
      const unindented = block.split('\n').map(line => line.startsWith('    ') ? line.slice(4) : line.startsWith('\t') ? line.slice(1) : line).join('\n');
      editor.setRangeText(unindented, lineStart, lineEnd, 'select');
      editor.selectionStart = Math.max(lineStart, start - 4);
      editor.selectionEnd = Math.max(editor.selectionStart, end - (block.length - unindented.length));
    } else {
      const indented = selected.includes('\n') ? selected.split('\n').map(line => '    ' + line).join('\n') : '    ' + selected;
      editor.setRangeText(indented, start, end, selected ? 'select' : 'end');
    }
  }
});

document.addEventListener('reset', event => {
  const result = event.target.querySelector('.result-target');
  if (result) result.replaceChildren();
});

document.addEventListener('htmx:responseError', event => {
  const target = event.detail.target;
  if (target) target.textContent = '请求未完成，请刷新页面后重试。';
});

document.addEventListener('htmx:sendError', event => {
  if (event.detail.target) event.detail.target.textContent = '连接已断开，请检查网络后重试。';
});
