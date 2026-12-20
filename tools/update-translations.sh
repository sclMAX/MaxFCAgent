#!/bin/sh
# SPDX-License-Identifier: LGPL-3.0-only
# Regenerate freecad/maxfcagent/translations (S3): lupdate merges the UI strings marked with translate(...) and
# QT_TRANSLATE_NOOP(...) into each language's .ts, and lrelease compiles it to one .qm per FreeCAD locale of that
# language (FreeCAD loads <name>_<locale>.qm, e.g. MaxFCAgent_es-AR.qm for "Spanish (Argentina)").
# Translate the .ts files (Qt Linguist: linguist6, or by hand) between the two steps:
#   tools/update-translations.sh          # update the .ts sources, then compile
#   tools/update-translations.sh compile  # compile only
# The language -> locales map below is repeated in tests/host/test_translations.py and
# tests/freecad/test_translations.py: change all three together.
set -eu
cd "$(dirname "$0")/.."
dir=freecad/maxfcagent/translations
lupdate=${LUPDATE:-lupdate6}
lrelease=${LRELEASE:-lrelease6}

if [ "${1:-}" != compile ]; then
    # lupdate 6.12 skips .py files when given a directory: pass them by name
    sources=$(find freecad/maxfcagent -name '*.py' -not -path '*/__pycache__/*' | sort)
    # shellcheck disable=SC2086 # one argument per file; no path in the package has a space
    "$lupdate" -no-obsolete -locations none -target-language es $sources -ts "$dir/MaxFCAgent_es.ts"
    # shellcheck disable=SC2086
    "$lupdate" -no-obsolete -locations none -target-language pt $sources -ts "$dir/MaxFCAgent_pt.ts"
fi
for locale in es-ES es-AR; do
    "$lrelease" -silent "$dir/MaxFCAgent_es.ts" -qm "$dir/MaxFCAgent_$locale.qm"
done
for locale in pt-PT pt-BR; do
    "$lrelease" -silent "$dir/MaxFCAgent_pt.ts" -qm "$dir/MaxFCAgent_$locale.qm"
done
