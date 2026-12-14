import process from 'node:process';
import { text } from 'node:stream/consumers';
import { baseCompile } from '@intlify/message-compiler';

function validateMessages(messages, path = []) {
  for (const [key, value] of Object.entries(messages)) {
    const messagePath = [...path, key];
    if (typeof value === 'string') {
      baseCompile(value, {
        jit: true,
        onError(error) {
          throw new Error(`Invalid Vue I18n message at ${messagePath.join('.')}: ${error.message}`);
        },
      });
    } else {
      validateMessages(value, messagePath);
    }
  }
}

try {
  validateMessages(JSON.parse(await text(process.stdin)));
} catch (error) {
  console.error(error.message);
  process.exitCode = 1;
}
