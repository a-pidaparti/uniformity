const area = document.querySelector('#item-photo');
const form = area.closest('form');
const input = form.elements.photo;
const catalog = form.elements.catalog_id;
const save = form.querySelector('button[type="submit"]');
const preview = document.querySelector('#pending-photo');
const status = document.querySelector('#item-photo-status');
const clear = document.querySelector('#clear-photo');
const retry = document.querySelector('#retry-photo');
const automatic = document.querySelector('#analyze-photo');
const edited = new Set();
let previewUrl;
let previewRequest;
let pending;

document.querySelector('#photo-tools').hidden = false;

form.addEventListener('input', ({ target }) => {
  if (!target.name || target === input) return;
  edited.add(target);
  target.classList.remove('suggested');
});

function resetAnalysis() {
  pending?.abort();
  pending = undefined;
  status.classList.remove("processing");
  retry.hidden = true;
  for (const field of form.querySelectorAll(".suggested")) {
    field.value = '';
    field.classList.remove('suggested');
  }
}

async function analyze() {
  const request = new AbortController();
  pending = request;
  status.classList.add("processing");
  retry.hidden = true;
  status.textContent = 'Reading garment details… You can keep typing.';
  const data = new URLSearchParams({catalog_id: catalog.value});
  try {
    const response = await fetch('/items/analyze', {
      method: 'POST', body: data, signal: request.signal
    });
    const result = await response.json();
    if (request !== pending) return;
    if (!response.ok) {
      throw new Error(typeof result.detail === 'string' ? result.detail : 'Analysis unavailable.');
    }
    let filled = 0;
    for (const [name, value] of Object.entries(result)) {
      const field = form.elements.namedItem(name);
      if (!field || edited.has(field) || field.value) continue;
      field.value = value;
      field.classList.add('suggested');
      filled++;
    }
    status.textContent = filled
      ? 'Filled ' + filled + ' fields. Review the highlighted details.'
      : 'No new details found. You can finish manually.';
    retry.hidden = filled > 0;
  } catch (error) {
    if (request !== pending) return;
    status.textContent = error.message + ' You can finish manually.';
    retry.hidden = false;
  } finally {
    if (request === pending) {
      pending = undefined;
      status.classList.remove("processing");
    }
  }
}

function selected() {
  resetAnalysis();
  previewRequest?.abort();
  if (previewUrl) URL.revokeObjectURL(previewUrl);
  preview.removeAttribute('src');
  preview.hidden = true;
  catalog.value = '';
  save.disabled = false;
  const file = input.files[0];
  clear.hidden = !file;
  status.textContent = '';
  if (!file) return;
  if (!file.size || file.size > 100 * 1024 * 1024) {
    input.value = '';
    clear.hidden = true;
    status.textContent = 'Choose a non-empty photo up to 100 MiB.';
    return;
  }
  save.disabled = true;
  status.textContent = 'Generating catalog photo… This may take a minute.';
  showPreview(file);
}

async function showPreview(file) {
  retry.hidden = true;
  const request = new AbortController();
  previewRequest = request;
  const body = new FormData();
  body.append('photo', file);
  try {
    const response = await fetch('/items/preview', { method: 'POST', body, signal: request.signal });
    if (!response.ok) throw new Error((await response.json()).detail);
    const blob = await response.blob();
    if (request.signal.aborted) return;
    catalog.value = response.headers.get('X-Catalog-Id');
    if (!catalog.value) throw new Error('Preview unavailable. Retry the photo.');
    save.disabled = false;
    previewUrl = URL.createObjectURL(blob);
    preview.src = previewUrl;
    preview.hidden = false;
    retry.hidden = true;
    status.textContent = 'Photo ready.';
    if (automatic?.checked) analyze();
  } catch (error) {
    if (!request.signal.aborted) {
      status.textContent = error.message;
      retry.hidden = false;
    }
  }
}

form.addEventListener('paste', event => {
  const images = Array.from(event.clipboardData.files).filter(file => file.type.startsWith('image/'));
  if (!images.length) return;
  event.preventDefault();
  if (images.length !== 1) {
    status.textContent = 'Paste one image at a time.';
    return;
  }
  const transfer = new DataTransfer();
  transfer.items.add(images[0]);
  input.files = transfer.files;
  selected();
});

// Keep the selected file and form values when a save fails.
form.addEventListener('submit', async event => {
  if (!input.files.length) return;
  event.preventDefault();
  if (!catalog.value || save.disabled) return;
  save.disabled = true;
  input.disabled = true;
  clear.disabled = true;
  const body = new FormData(form);
  try {
    const response = await fetch(form.action, { method: 'POST', body });
    if (!response.ok) {
      const page = new DOMParser().parseFromString(await response.text(), 'text/html');
      throw new Error(page.querySelector('[role="alert"] p')?.textContent || 'Could not save. Try again.');
    }
    location.assign(response.url);
  } catch (error) {
    status.textContent = error.message;
    save.disabled = input.disabled = clear.disabled = false;
  }
});

input.addEventListener('change', selected);
clear.addEventListener('click', () => {
  input.value = '';
  selected();
  input.focus();
});
retry.addEventListener('click', () => preview.hidden ? showPreview(input.files[0]) : analyze());
automatic?.addEventListener('change', () => {
  resetAnalysis();
  status.textContent = '';
  if (automatic.checked && !preview.hidden) analyze();
  if (input.files.length && preview.hidden) retry.hidden = false;
});
