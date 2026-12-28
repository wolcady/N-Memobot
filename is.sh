#!/usr/bin/env bash
# Kısayol: gerçek betik tools/wsl/is.sh. Kök dizinden de çağrılabilsin diye (28.12.2026: yolu her seferinde
# yazmak gereksiz sürtünme). Tüm argümanlar olduğu gibi aktarılır.
exec "$(dirname "$0")/tools/wsl/is.sh" "$@"
