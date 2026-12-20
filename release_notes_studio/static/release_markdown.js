(function (global) {
  'use strict';

  function safeMarkdownHref(value) {
    const target = value.startsWith('<') && value.endsWith('>') ? value.slice(1, -1) : value;
    if (!/^(?:https?:\/\/|mailto:)/i.test(target)) return null;
    try {
      const url = new URL(target);
      return ['http:', 'https:', 'mailto:'].includes(url.protocol) ? url.href : null;
    } catch {
      return null;
    }
  }

  function appendInlineMarkdown(parent, text) {
    const document = parent.ownerDocument;
    const pattern = /!\[(?:\\.|[^\]])*\]\([^)\n]*\)|(`+)([^`]+?)\1|\[((?:\\.|[^\]])+)\]\(([^)\s]+)(?:\s+["']([^"']*)["'])?\)|\*\*(.+?)\*\*|__(.+?)__|~~(.+?)~~|\*(.+?)\*|_(.+?)_/g;
    const extendedLinks = [...text.matchAll(/\[((?:\\.|[^\]])+)\]\((https?:\/\/[^()\s]+(?:\([^()\s]*\)[^()\s]*)*)(?:\s+["'][^"']*["'])?\)/g)]
      .filter((match) => match.index === 0 || text[match.index - 1] !== '!');
    const extendedLinkIndexes = new Set(extendedLinks.map((match) => match.index));
    const matches = [
      ...[...text.matchAll(pattern)].filter((match) => !extendedLinkIndexes.has(match.index)),
      ...extendedLinks.map((match) => Object.assign([match[0], undefined, undefined, match[1], match[2]], { index: match.index })),
    ].sort((first, second) => first.index - second.index);
    let previousIndex = 0;
    for (const match of matches) {
      const index = match.index;
      if (index > previousIndex) parent.append(document.createTextNode(text.slice(previousIndex, index)));
      if (match[0].startsWith('![')) {
        parent.append(document.createTextNode(match[0]));
      } else if (match[2] !== undefined) {
        const code = document.createElement('code');
        code.textContent = match[2];
        parent.append(code);
      } else if (match[3] !== undefined) {
        const href = safeMarkdownHref(match[4]);
        if (href) {
          const link = document.createElement('a');
          link.href = href;
          link.target = '_blank';
          link.rel = 'noopener noreferrer';
          link.textContent = match[3].replace(/\\([\\[\]])/g, '$1');
          parent.append(link);
        } else {
          parent.append(document.createTextNode(match[0]));
        }
      } else {
        const element = document.createElement(match[6] !== undefined || match[7] !== undefined ? 'strong' : match[8] !== undefined ? 'del' : 'em');
        element.textContent = match[6] ?? match[7] ?? match[8] ?? match[9] ?? match[10];
        parent.append(element);
      }
      previousIndex = index + match[0].length;
    }
    if (previousIndex < text.length) parent.append(document.createTextNode(text.slice(previousIndex)));
  }

  function render(root, markdown) {
    const document = root.ownerDocument;
    root.replaceChildren();
    const lines = markdown.replace(/\r\n?/g, '\n').split('\n');
    let index = 0;
    while (index < lines.length) {
      const line = lines[index];
      if (!line.trim()) {
        index += 1;
        continue;
      }

      const fence = line.match(/^\s*(`{3,}|~{3,})/);
      if (fence) {
        const closingFence = new RegExp(`^\\s*${fence[1][0]}{${fence[1].length},}\\s*$`);
        const codeLines = [];
        index += 1;
        while (index < lines.length && !closingFence.test(lines[index])) {
          codeLines.push(lines[index]);
          index += 1;
        }
        if (index < lines.length) index += 1;
        const pre = document.createElement('pre');
        const code = document.createElement('code');
        code.textContent = codeLines.join('\n');
        pre.append(code);
        root.append(pre);
        continue;
      }

      const heading = line.match(/^ {0,3}(#{1,6})\s+(.+?)\s*#*\s*$/);
      if (heading) {
        const element = document.createElement(`h${heading[1].length}`);
        appendInlineMarkdown(element, heading[2]);
        root.append(element);
        index += 1;
        continue;
      }

      if (/^\s*(?:-{3,}|\*{3,}|_{3,})\s*$/.test(line)) {
        root.append(document.createElement('hr'));
        index += 1;
        continue;
      }

      if (/^\s*>/.test(line)) {
        const quote = document.createElement('blockquote');
        while (index < lines.length && /^\s*>/.test(lines[index])) {
          const paragraph = document.createElement('p');
          appendInlineMarkdown(paragraph, lines[index].replace(/^\s*>\s?/, ''));
          quote.append(paragraph);
          index += 1;
        }
        root.append(quote);
        continue;
      }

      const listMatch = line.match(/^\s*([-*+]\s+|\d+[.)]\s+)(.*)$/);
      if (listMatch) {
        const ordered = /^\d/.test(listMatch[1]);
        const list = document.createElement(ordered ? 'ol' : 'ul');
        while (index < lines.length) {
          const itemMatch = lines[index].match(/^\s*([-*+]\s+|\d+[.)]\s+)(.*)$/);
          if (!itemMatch || /^\d/.test(itemMatch[1]) !== ordered) break;
          const item = document.createElement('li');
          appendInlineMarkdown(item, itemMatch[2]);
          list.append(item);
          index += 1;
        }
        root.append(list);
        continue;
      }

      const paragraph = document.createElement('p');
      const paragraphLines = [];
      while (index < lines.length && lines[index].trim()) {
        if (paragraphLines.length && (/^\s*(?:`{3,}|~{3,})/.test(lines[index])
          || /^ {0,3}#{1,6}\s/.test(lines[index])
          || /^\s*>/.test(lines[index])
          || /^\s*(?:[-*+]\s+|\d+[.)]\s+)/.test(lines[index])
          || /^\s*(?:-{3,}|\*{3,}|_{3,})\s*$/.test(lines[index]))) break;
        paragraphLines.push(lines[index]);
        index += 1;
      }
      appendInlineMarkdown(paragraph, paragraphLines.join(' '));
      root.append(paragraph);
    }
  }

  global.ReleaseMarkdown = Object.freeze({ render });
})(window);
