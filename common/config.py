"""Load the shared NEX configuration at server startup."""
import tomllib

from common.paths import ROOT

with (ROOT / 'config.toml').open('rb') as config_file:
    CONFIG = tomllib.load(config_file)
