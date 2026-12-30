import { Marked } from 'marked';
import katex from 'katex';
import 'katex/dist/katex.min.css';

export function slugifyHeading(text) {
  return String(text || '')
    .toLowerCase()
    .replace(/<[^>]+>/g, '')
    .replace(/&[a-z0-9#]+;/gi, '')
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/^-+|-+$/g, '') || 'section';
}

function createMarkdownRenderer() {
  const instance = new Marked({ gfm: true, breaks: false });

  instance.use({
    renderer: {
      heading({ tokens, depth }) {
        const html = this.parser.parseInline(tokens);
        const plainText = tokens.map((t) => t.raw || t.text || '').join('');
        const id = slugifyHeading(plainText);
        return `<h${depth} id="${id}">${html}</h${depth}>\n`;
      },
    },
    extensions: [
      {
        name: 'blockMath',
        level: 'block',
        start(src) {
          return src.match(/\$\$/)?.index;
        },
        tokenizer(src) {
          const match = src.match(/^\$\$([\s\S]+?)\$\$(?:\n+|$)/);
          if (match) {
            return {
              type: 'blockMath',
              raw: match[0],
              text: match[1].trim(),
            };
          }
        },
        renderer(token) {
          return `<div class="math-block">${katex.renderToString(token.text, {
            displayMode: true,
            throwOnError: false,
          })}</div>\n`;
        },
      },
      {
        name: 'inlineDisplayMath',
        level: 'inline',
        start(src) {
          return src.match(/\$\$/)?.index;
        },
        tokenizer(src) {
          const match = src.match(/^\$\$([\s\S]+?)\$\$/);
          if (match) {
            return {
              type: 'inlineDisplayMath',
              raw: match[0],
              text: match[1].trim(),
            };
          }
        },
        renderer(token) {
          return `<div class="math-block">${katex.renderToString(token.text, {
            displayMode: true,
            throwOnError: false,
          })}</div>`;
        },
      },
      {
        name: 'inlineMath',
        level: 'inline',
        start(src) {
          const idx = src.search(/(?<!\\)\$(?!\$)/);
          return idx === -1 ? undefined : idx;
        },
        tokenizer(src) {
          const match = src.match(/^\$((?:\\.|[^$\\\n])+?)\$/);
          if (match) {
            return {
              type: 'inlineMath',
              raw: match[0],
              text: match[1].trim(),
            };
          }
        },
        renderer(token) {
          return katex.renderToString(token.text, {
            displayMode: false,
            throwOnError: false,
          });
        },
      },
    ],
  });

  return instance;
}

const sharedMarked = createMarkdownRenderer();

export function renderMarkdownWithMath(markdown) {
  try {
    return sharedMarked.parse(markdown || '');
  } catch (e) {
    return `<p>Error rendering markdown: ${e.message}</p>`;
  }
}

export function extractMarkdownSections(markdown) {
  if (!markdown) return [];
  const sections = [];
  const seenIds = new Set();
  for (const line of markdown.split('\n')) {
    const match = line.match(/^##\s+(.+?)\s*$/);
    if (!match) continue;
    const rawTitle = match[1].replace(/\*\*/g, '').replace(/`/g, '').trim();
    const id = slugifyHeading(match[1]);
    if (!seenIds.has(id)) {
      seenIds.add(id);
      sections.push({ id, title: rawTitle });
    }
  }
  return sections;
}
