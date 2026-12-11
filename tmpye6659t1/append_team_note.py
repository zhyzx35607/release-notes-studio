import pathlib
import sys
path = pathlib.Path(sys.argv[1])
markdown = path.read_text(encoding='utf-8')
path.write_text(markdown + '\n<!-- 团队补充 -->\n', encoding='utf-8')
