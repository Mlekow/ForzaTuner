// Layout strings are paired on the element. Dynamic labels use tr(zh, en).
const $ = (id) => document.getElementById(id);
const tr = (zh, en) => (document.documentElement.lang === 'en' ? en : zh);
function node(tag, content, cls) {
  const el = document.createElement(tag);
  if (cls) el.className = cls;
  if (content != null) el.textContent = content;
  return el;
}
function setLanguage(lang) {
  document.documentElement.lang = lang;
  document.querySelectorAll('[data-en]').forEach((el) => {
    el.dataset.zh ??= el.textContent;
    el.textContent = tr(el.dataset.zh, el.dataset.en);
  });
  document.querySelectorAll('[data-placeholder]').forEach((el) => {
    el.placeholder = tr(...el.dataset.placeholder.split('|'));
  });
  $('language').textContent = tr('EN', '中');
}
setLanguage(localStorage.getItem('ft_lang') || 'zh-CN');
$('language').onclick = () => {
  localStorage.setItem('ft_lang', tr('en', 'zh-CN'));
  location.reload();
};
document.documentElement.dataset.theme = localStorage.getItem('ft_theme') || 'dark';
$('theme').onclick = () => {
  const root = document.documentElement;
  root.dataset.theme = root.dataset.theme === 'light' ? 'dark' : 'light';
  localStorage.setItem('ft_theme', root.dataset.theme);
  window.dispatchEvent(new Event('themechange'));
};
