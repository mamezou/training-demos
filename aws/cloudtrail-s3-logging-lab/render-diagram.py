#!/usr/bin/env python3
"""Render this lab's simple draw.io boxes and connectors locally with Graphviz.

No browser, network access or Python packages are required. Graphviz must be installed.
This renderer supports the subset of draw.io styles used by architecture.drawio.
"""
import argparse
import json
from pathlib import Path
import subprocess
import xml.etree.ElementTree as ET


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--format', choices=('svg', 'png'), default='svg',
                        help='Output format (default: text SVG; PNG is for local use only)')
    args = parser.parse_args()
    directory = Path(__file__).resolve().parent
    cells = ET.parse(directory / 'architecture.drawio').findall('.//mxCell')
    quote = lambda value: json.dumps(value, ensure_ascii=False)
    lines = ['digraph lab {',
             'graph [bgcolor="white", overlap=true, splines=polyline, pad=0.3, dpi=144];',
             'node [fontname="Noto Sans CJK JP", pin=true];',
             'edge [fontname="Noto Sans CJK JP", fontsize=11, color="#475569"];']
    for cell in cells:
        if cell.get('vertex') != '1':
            continue
        geometry = cell.find('mxGeometry')
        x, y, width, height = [float(geometry.get(k, '0')) for k in ('x', 'y', 'width', 'height')]
        style = dict(part.split('=', 1) for part in cell.get('style', '').split(';') if '=' in part)
        label = cell.get('value', '')
        attrs = {'label': label, 'pos': f'{x + width/2},{640 - y - height/2}!',
                 'width': str(width/72), 'height': str(height/72),
                 'fontsize': style.get('fontSize', '14'),
                 'shape': 'box', 'style': 'rounded,filled',
                 'fillcolor': style.get('fillColor', '#ffffff'),
                 'color': style.get('strokeColor', '#ffffff')}
        if cell.get('id') == 'boundary':
            # Keep the enclosing region label without covering nodes or edges.
            attrs.update(label=label, shape='plaintext', height='0.4',
                         pos=f'{x + width/2},{640-y-25}!')
        elif cell.get('id') in {'title', 'note', 'lifecycle'}:
            attrs.update(shape='plaintext', style='solid')
        lines.append(f'{quote(cell.get("id"))} [' + ','.join(f'{k}={quote(v)}' for k, v in attrs.items()) + '];')
    for cell in cells:
        if cell.get('edge') == '1':
            lines.append(f'{quote(cell.get("source"))} -> {quote(cell.get("target"))} '
                         f'[label={quote(cell.get("value", ""))}];')
    lines.append('}')
    subprocess.run(['neato', '-n2', f'-T{args.format}', '-o',
                    str(directory / f'architecture.{args.format}')],
                   input='\n'.join(lines), text=True, check=True)


if __name__ == '__main__':
    main()
