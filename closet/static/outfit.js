const suggest = document.querySelector('#suggest-outfit');
const form = suggest.form;
const status = document.querySelector('#outfit-status');
let revision = 0;

form.addEventListener('input', () => {
  revision += 1;
  status.textContent = '';
});

suggest.addEventListener('click', async () => {
  const requested = revision;
  suggest.disabled = true;
  status.textContent = 'Asking Codex for an outfit…';
  try {
    const response = await fetch('/outfits/suggest', { method: 'POST', body: new FormData(form) });
    const result = await response.json();
    if (!response.ok) throw new Error(result.detail || 'Outfit suggestion unavailable.');
    if (revision !== requested) return;
    for (const radio of form.querySelectorAll('input[type="radio"]')) {
      radio.checked = radio.value === (result[radio.name] ?? '');
    }
    status.textContent = result.why;
  } catch (error) {
    if (revision === requested) status.textContent = error.message;
  } finally {
    suggest.disabled = false;
  }
});
