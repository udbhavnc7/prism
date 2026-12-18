# Third-party materials

The Ribbon Field shaders and component, Lumen CTA, Constellation field, and adapted Meridian button come from the ThreeUI Community repository at commit `68802d5428071ada5c20db8094b1649e6bb770ed`. The original MIT copyright and license are included with both source and distribution. [Upstream revision](https://github.com/MengTo/threeui/tree/68802d5428071ada5c20db8094b1649e6bb770ed) · [Original notice](web/public/ThreeUI-LICENSE.txt)

Additional UI components, patterns, and shaders incorporate adapted MIT / MIT+Commons-Clause primitives from ShaderGradient (`@shadergradient/react`), PatternCraft (`megh-bari/pattern-craft`), Neat (`@firecms/neat`), Tailark (`tailark/blocks`), Skiper UI (`skiper-ui.com`), Craftwork curated open-source kits (`magicuidesign/magicui`, `educlopez/smoothui`), and Kokonut UI (`kokonut-labs/kokonutui`). [UI Kit notices](web/public/UI-KIT-LICENSES.txt)

The web build collects license and notice files from JavaScript packages that contribute modules to the shipped bundle. Open `/THIRD-PARTY-NOTICES.txt` on a running production build to read them. Python packages and base-image packages carry their own licenses in the installed distribution.

The three demonstration datasets in `data/` can be regenerated using the deterministic local generator. [Dataset generator](scripts/make_sample_data.py)

The public release excludes the separately sourced project blueprint PDF. The Apache-2.0 license covers PRISM’s original application code.

To create a source snapshot from a reviewed commit, run `git archive --format=zip --prefix=prism/ --output=../prism-source.zip HEAD`. Verify the selected project license and included notices before distribution.
