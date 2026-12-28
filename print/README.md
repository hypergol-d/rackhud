# RackHUD print pieces

- `quick-start.pdf`: two-sided 4 × 6 inch card, front then back. Print at actual size; if duplexing, flip on the long edge.
- `poe-warning.pdf`: one nominal 40 × 12 mm warning for the Pi’s USB-C power port on PoE units only.
- `poe-warning-labels.pdf`: 72 copies on US Letter. Print at actual size on full-sheet label stock or plain paper. Cut along the borders. Not aligned to pre-cut stock.

## Regenerate locally

Run from this directory with `qrencode`, Chromium and Poppler installed:

```sh
qrencode -t SVG -l M -m 4 -o start-qr.svg https://hyprmini.com/rackhud/start
profile=$(mktemp -d "${TMPDIR:?}/rackhud-print.XXXXXX")
trap 'rm -rf -- "$profile"' EXIT
print_pdf() {
  chromium --headless --disable-gpu --no-pdf-header-footer \
    --user-data-dir="$profile" --print-to-pdf="$PWD/$1" "file://$PWD/$2"
}
print_pdf quick-start.pdf quick-start.html
print_pdf poe-warning-labels.pdf poe-warning-labels.html
print_pdf poe-warning.pdf 'poe-warning-labels.html?single'
```

Check the page dimensions with `pdfinfo`. To test the QR from the actual deliverable, render the front with `pdftoppm -f 1 -l 1 -r 180 -png quick-start.pdf "$profile/card"`, then run `zbarimg --raw "$profile/card-1.png"`. It must read `https://hyprmini.com/rackhud/start`.

The setup guide’s browser screenshots are in `shots/`.
