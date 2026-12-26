const loading = new Map();
export async function assistantAssets(...names) {
  if (!document.querySelector('link[data-assistant-style]')) {
    const style = document.createElement('link');
    style.rel = 'stylesheet'; style.href = '/assistant-assets/operator.css'; style.dataset.assistantStyle = '1';
    document.head.append(style);
  }
  await Promise.all(names.map(name => {
    if (!loading.has(name)) loading.set(name, new Promise((resolve, reject) => {
      const script = document.createElement('script'); script.src = '/assistant-assets/' + name + '.js';
      script.onload = resolve;
      script.onerror = () => { loading.delete(name); script.remove(); reject(new Error('O assistente está indisponível.')); };
      document.head.append(script);
    }));
    return loading.get(name);
  }));
}
