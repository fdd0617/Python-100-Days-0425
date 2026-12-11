function sizeInputs(root) {
  root.querySelectorAll('.code-input').forEach(input => {
    const resize = () => { input.style.width = Math.min(45, Math.max(10, (input.value || input.placeholder).length + 2)) + 'ch'; };
    input.addEventListener('input', resize);
    resize();
  });
}
document.addEventListener('DOMContentLoaded', () => sizeInputs(document));
document.addEventListener('reset', event => { const result = event.target.querySelector('.result-target'); if (result) result.replaceChildren(); setTimeout(() => sizeInputs(event.target), 0); });
document.addEventListener('input', event => {
  if (!event.target.classList.contains('code-input')) return;
  const form = event.target.closest('form');
  form.querySelectorAll('[name="' + CSS.escape(event.target.name) + '"]').forEach(input => { input.value = event.target.value; });
});
document.addEventListener('htmx:responseError', event => {
  const target = event.detail.target;
  if (target) target.textContent = '请求未完成，请刷新页面后重试。';
});
document.addEventListener('htmx:sendError', event => {
  if (event.detail.target) event.detail.target.textContent = '连接已断开，请检查网络后重试。';
});
document.addEventListener('htmx:beforeSwap', event => {
  if (event.detail.xhr.getResponseHeader('HX-Redirect')) return;
});
