#!/bin/sh
# Runs inside a Debian container: /s holds the staged trees (read-only), /out gets the packages.
set -eu
for d in /s/*/DEBIAN; do
  tree=${d%/DEBIAN}
  name=$(sed -n 's/^Package: //p' "$d/control")
  version=$(sed -n 's/^Version: //p' "$d/control")
  arch=$(sed -n 's/^Architecture: //p' "$d/control")
  for s in "$d"/preinst "$d"/postinst "$d"/prerm "$d"/postrm; do
    [ ! -f "$s" ] || sh -n "$s"
  done
  # Fixed timestamps and order: the same source gives the same package
  SOURCE_DATE_EPOCH=${SOURCE_DATE_EPOCH:-1767225600} \
    dpkg-deb --root-owner-group -Zxz -z6 --build "$tree" "/out/${name}_${version}_${arch}.deb"
done
