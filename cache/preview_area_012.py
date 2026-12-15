import base64
import subprocess
from pathlib import Path

import cv2

from autoclash.vision.battle import deployment_mask, deployment_sides


folder = Path(__file__).parent / 'test_runs/search_20261212_233148_885981'
source = folder / '012_OPPONENT_PREVIEW.png'
frame = cv2.imread(str(source))
height, width = frame.shape[:2]
area = deployment_mask(frame)
contours, _ = cv2.findContours(area, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
paths = []
for contour in contours:
    polygon = cv2.approxPolyDP(contour, 2, True).reshape(-1, 2)
    paths.append('M'+' L'.join(f'{col} {row}' for col, row in polygon)+' Z')
points = ''.join(f'<circle cx="{column}" cy="{row}" r="5" fill="yellow" stroke="black"/>'
                 for side in deployment_sides(frame).values() for column, row in side)
image = base64.b64encode(source.read_bytes()).decode()
svg = f'''<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" width="{width}" height="{height}">
<image width="{width}" height="{height}" xlink:href="data:image/png;base64,{image}"/>
<path d="{' '.join(paths)}" fill="#00eeff" fill-opacity="0.56" fill-rule="evenodd" stroke="#00ffff" stroke-width="4"/>
{points}</svg>'''
subprocess.run(['rsvg-convert', '-o', str(folder / '012_area.png')], input=svg.encode(), check=True)
