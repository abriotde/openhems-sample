#!/bin/env bash

uv run pytest --cov --cov-report=xml \
          --ignore=tests/test_emhass_adapter.py \
          --ignore=src/openhems/emhass

