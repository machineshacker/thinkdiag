# CDCM static site

A fully self-contained static site. It makes no requests to outside hosts, so it works from a
file share, any static web host, or completely offline. Copy the whole `site/` folder and keep
its layout:

```
index.html                 the page (CSS, page script and the heater timing diagram are inline)
fonts/fonts.css            @font-face rules for the local fonts
fonts/*.woff2              Barlow Condensed, Source Sans 3, JetBrains Mono (Latin + Latin-Ext)
fonts/OFL-*.txt            font licenses (SIL Open Font License 1.1)
vendor/mermaid.min.js      Mermaid 10.9.1, draws the operating-state diagram
vendor/mermaid-LICENSE.txt Mermaid license (MIT)
```

Checked by rendering `index.html` from `file://` in headless Edge: the fonts load and the
state diagram draws.

Source material for the page: `../CDCM_firmware.md`, `../../analysis/`, the A306 MY2011 wiring
diagrams (sheet 9, "Heater") and the CAN traces in the Think-Docs share.
