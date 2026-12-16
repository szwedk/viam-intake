"""Finder layout consumed by dmgbuild. No Finder automation or GUI session required."""
from pathlib import Path

app = Path(defines['app'])
art = Path(defines['art'])
files = [str(app)]
symlinks = {'Applications': '/Applications'}
format = 'UDZO'
filesystem = 'HFS+'
background = str(art / 'install.png')
icon = str(art / 'Intake.icns')
window_rect = ((220, 140), (640, 356))
icon_locations = {app.name: (157, 206), 'Applications': (483, 206)}
icon_size = 116
text_size = 13
default_view = 'icon-view'
