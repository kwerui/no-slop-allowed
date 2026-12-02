"""Read the existing CLI/Backend creative config, never financial authorization."""
import os
from pathlib import Path
from .media import read_json


def read_configuration():
    location=os.environ.get('SLON_CREATIVE_CONFIG')
    if not location:return {},None
    path=Path(location).resolve()
    data=read_json(path,max_bytes=512*1024)
    if not isinstance(data,dict):raise ValueError('Creative configuration must be an object')
    return data,path.parent
