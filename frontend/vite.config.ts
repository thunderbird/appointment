import { sentryVitePlugin } from '@sentry/vite-plugin';
import { fileURLToPath, URL } from 'node:url';

import { defineConfig, loadEnv, WatchOptions } from 'vite';
import vue from '@vitejs/plugin-vue';
import { createI18n } from 'vue-i18n';
import en from './src/locales/en.json';

const htmlEntities: Record<string, string> = {
  '&': '&amp;',
  '<': '&lt;',
  '>': '&gt;',
  '"': '&quot;',
  "'": '&#39;',
};

const { t, te } = createI18n({ legacy: false, locale: 'en', messages: { en } }).global;

// https://vitejs.dev/config/
export default defineConfig(({ mode }) => {
  // Load env file based on `mode` in the current working directory.
  const env = loadEnv(mode, process.cwd());

  // Build watch options
  const watch = {
    usePolling: env.VITE_SERVER_WATCH_POLLING === 'true',
  } as WatchOptions;
  if (env.VITE_SERVER_WATCH_INTERVAL) {
    watch.interval = Number(env.VITE_SERVER_WATCH_INTERVAL);
  }
  if (env.VITE_SERVER_WATCH_BINARY_INTERVAL) {
    watch.binaryInterval = Number(env.VITE_SERVER_WATCH_BINARY_INTERVAL);
  }

  return {
    plugins: [
      {
        name: 'appointment-html-localization',
        transformIndexHtml: {
          order: 'pre',
          handler(html) {
            return html.replace(/%APP_HTML_(\w+)%/g, (_match, key: string) => {
              const messageKey = `app.${key}`;
              if (!te(messageKey)) {
                throw new Error(`Missing English HTML localization message: ${messageKey}`);
              }
              return t(messageKey).replace(/[&<>"']/g, (character) => htmlEntities[character]);
            });
          },
        },
      },
      vue({
        script: {
          defineModel: true,
        },
      }),
      sentryVitePlugin({
        org: 'thunderbird',
        project: 'appointment-frontend',
      }),
    ],
    resolve: {
      alias: {
        '@': fileURLToPath(new URL('./src', import.meta.url)),
      },
      extensions: ['.ts', '.js', '.vue'],
    },

    server: {
      host: '0.0.0.0',
      watch: watch,
    },

    build: {
      sourcemap: true,
    },
  };
});
