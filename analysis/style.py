"""Plot style: Times New Roman, falling back to metric-compatible serif fonts."""
import logging

SERIF = ['Times New Roman', 'Nimbus Roman', 'Liberation Serif', 'DejaVu Serif']

logging.getLogger('matplotlib.font_manager').setLevel(logging.ERROR)
