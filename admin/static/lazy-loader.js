/* Load optional UI features on first use; every asset is local and loaded once. */
window.WBLazy = (() => {
  const scripts = new Map();
  const tasks = new Map();

  function loadScript(src) {
    if (!scripts.has(src)) {
      const promise = new Promise((resolve, reject) => {
        const el = document.createElement('script');
        el.src = src;
        el.async = false;
        el.addEventListener('load', () => resolve(src), {once: true});
        el.addEventListener('error', () => {
          scripts.delete(src);
          el.remove();
          reject(new Error('资源加载失败，请检查网络后重试'));
        }, {once: true});
        document.head.append(el);
      });
      scripts.set(src, promise);
    }
    return scripts.get(src);
  }

  function loadStyle(href) {
    if (document.querySelector('link[data-wb-lazy="' + href + '"]')) return Promise.resolve(href);
    return new Promise(resolve => {
      const el = document.createElement('link');
      el.rel = 'stylesheet';
      el.href = href;
      el.dataset.wbLazy = href;
      el.addEventListener('load', () => resolve(href), {once: true});
      el.addEventListener('error', () => resolve(href), {once: true});
      document.head.append(el);
    });
  }

  function task(key, run) {
    if (!tasks.has(key)) {
      tasks.set(key, run().catch(error => {
        tasks.delete(key);
        throw error;
      }));
    }
    return tasks.get(key);
  }

  const dateTimePicker = () => task('date-picker', () => loadScript('/static/date-time-picker.js'));

  return {
    dateTimePicker,
    review: () => task('review', async () => {
      await dateTimePicker();
      await loadScript('/static/review-improvements.js');
    }),
    growth: () => task('growth', async () => {
      await Promise.all([
        loadStyle('/static/growth_center.css'),
        loadScript('/static/growth_center.js'),
      ]);
    }),
    releaseNotes: () => task('release-notes', async () => {
      await Promise.all([
        loadScript('/static/vendor/marked-12.0.2.min.js'),
        loadScript('/static/vendor/dompurify-3.4.17.min.js'),
      ]);
      await loadScript('/static/release-notes.js');
    }),
    phone: () => task('phone', () => loadScript('/static/phone-session.js')),
    benefits: async () => {
      await loadScript('/static/benefits.js');
      return window.WBBenefits?.claimAll();
    },
  };
})();
