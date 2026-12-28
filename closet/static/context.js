const contexts = document.querySelector('.contexts');

// Inspection changes save independently. A later item save must not replay stale tags.
contexts.form.addEventListener('formdata', event => event.formData.delete('contexts'));
contexts.addEventListener('change', async ({ target }) => {
  const message = contexts.querySelector('[role="status"]');
  target.disabled = true;
  message.textContent = '';
  try {
    const response = await fetch(contexts.form.action + '/context', {
      method: 'POST',
      body: new URLSearchParams({ context: target.value, selected: target.checked })
    });
    if (!response.ok) throw new Error();
  } catch {
    target.checked = !target.checked;
    message.textContent = 'Could not confirm the change. Reload to check your tags.';
  } finally {
    target.disabled = false;
  }
});
