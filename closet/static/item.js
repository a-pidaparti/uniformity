const area = document.querySelector('#item-photo');
const form = area.closest('form');
const input = form.elements.photo;
const preview = document.querySelector('#pending-photo');
const status = document.querySelector('#item-photo-status');
const clear = document.querySelector('#clear-photo');
const retry = document.querySelector('#retry-photo');
const automatic = document.querySelector('#analyze-photo');
const edited = new Set();
const suggested = new Set();
let previewUrl;
let pending;

document.querySelector('#photo-tools').hidden = false;

form.addEventListener('input', ({ target }) => {
  if (!target.name || target === input) return;
  edited.add(target);
  suggested.delete(target);
  target.classList.remove('suggested');
});

function resetAnalysis() {
  pending?.abort();
  pending = undefined;
  status.classList.remove("processing");
  retry.hidden = true;
  for (const field of suggested) {
    field.value = '';
    field.classList.remove('suggested');
  }
  suggested.clear();
}

async function analyze() {
  const request = new AbortController();
  pending = request;
  status.classList.add("processing");
  retry.hidden = true;
  status.textContent = 'Reading garment details… You can keep typing.';
  const data = new FormData();
  data.append('photo', input.files[0]);
  try {
    const response = await fetch('/items/analyze', {
      method: 'POST', body: data, signal: request.signal
    });
    const result = await response.json();
    if (request !== pending) return;
    if (!response.ok) {
      throw new Error(typeof result.detail === 'string' ? result.detail : 'Analysis unavailable.');
    }
    for (const [name, value] of Object.entries(result)) {
      const field = form.elements.namedItem(name);
      if (!field || edited.has(field) || field.value) continue;
      field.value = value;
      field.classList.add('suggested');
      suggested.add(field);
    }
    status.textContent = suggested.size
      ? 'Filled ' + suggested.size + ' fields. Review the highlighted details.'
      : 'No new details found. You can finish manually.';
    retry.hidden = suggested.size > 0;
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
  if (previewUrl) URL.revokeObjectURL(previewUrl);
  preview.removeAttribute('src');
  preview.hidden = true;
  const file = input.files[0];
  clear.hidden = !file;
  status.textContent = '';
  if (!file) return;
  const supported = /image\/(jpeg|png|webp|heic|heif)$/i.test(file.type) ||
    /\.(jpe?g|png|webp|heic|heif)$/i.test(file.name);
  if (!supported || !file.size || file.size > 25 * 1024 * 1024) {
    input.value = '';
    clear.hidden = true;
    status.textContent = 'Choose one JPEG, PNG, WebP or HEIC image up to 25 MiB.';
    return;
  }
  previewUrl = URL.createObjectURL(file);
  preview.src = previewUrl;
  preview.hidden = false;
  status.textContent = 'Photo selected.';
  if (automatic?.checked) analyze();
}

preview.addEventListener('error', () => {
  preview.hidden = true;
  if (input.files.length && !pending) status.textContent = 'Preview unavailable. Check the selected file.';
});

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

input.addEventListener('change', selected);
clear.addEventListener('click', () => {
  input.value = '';
  selected();
  input.focus();
});
retry.addEventListener('click', analyze);
automatic?.addEventListener('change', () => {
  resetAnalysis();
  status.textContent = '';
  if (automatic.checked && input.files.length) analyze();
});
