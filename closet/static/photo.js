const form = document.querySelector('#photo-form');
const preview = document.querySelector('#preview-button');
const apply = document.querySelector('#apply-photo');
const image = document.querySelector('#result');
const placeholder = document.querySelector('#preview-placeholder');
const status = document.querySelector('#photo-status');
let imageUrl;
let revision = 0;

function clearPreview() {
  revision += 1;
  apply.disabled = true;
  image.hidden = true;
  placeholder.hidden = false;
  if (imageUrl) {
    URL.revokeObjectURL(imageUrl);
    image.removeAttribute('src');
    imageUrl = undefined;
  }
}

form.addEventListener('input', () => {
  clearPreview();
  status.textContent = '';
});

preview.addEventListener('click', async () => {
  if (!form.reportValidity()) return;
  clearPreview();
  const requestRevision = revision;
  preview.disabled = true;
  status.textContent = 'Preparing preview…';
  try {
    const response = await fetch(form.dataset.preview, { method: 'POST', body: new FormData(form) });
    if (!response.ok) {
      const hint = response.status === 409 ? 'Reopen the item and try again.' : 'Check your crop and rotation values.';
      throw new Error(hint);
    }
    const blob = await response.blob();
    if (revision !== requestRevision) return;
    imageUrl = URL.createObjectURL(blob);
    image.src = imageUrl;
    image.hidden = false;
    placeholder.hidden = true;
    apply.disabled = false;
    status.textContent = 'Preview ready.';
  } catch (error) {
    if (revision === requestRevision) status.textContent = error.message;
  } finally {
    preview.disabled = false;
  }
});

const suggest = document.querySelector('#suggest-photo');
suggest.addEventListener('click', async () => {
  clearPreview();
  const requestRevision = revision;
  suggest.disabled = true;
  status.textContent = 'Asking Codex to inspect the photo…';
  try {
    const response = await fetch(form.dataset.preview.replace(/edit$/, 'suggest'), {
      method: 'POST', body: new FormData(form)
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.detail || 'Photo suggestion unavailable.');
    if (revision !== requestRevision) return;
    for (const [name, value] of Object.entries(result)) {
      form.elements.namedItem(name).value = value;
    }
    preview.click();
  } catch (error) {
    if (revision === requestRevision) status.textContent = error.message;
  } finally {
    suggest.disabled = false;
  }
});
