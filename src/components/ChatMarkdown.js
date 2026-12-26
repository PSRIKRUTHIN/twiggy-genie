import { createElement } from 'react';
import Markdown from 'react-markdown';
import remarkGfm from 'remark-gfm';

const components = {
  table: ({ children }) => createElement('div', { className: 'overflow-x-auto' },
    createElement('table', null, children)),
};

export function ChatMarkdown({ text }) {
  return createElement(Markdown, {
    remarkPlugins: [remarkGfm], skipHtml: true, disallowedElements: ['img'], components,
  }, text);
}
