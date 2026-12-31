# Theming

Colors, fonts, logos and images change without a rebuild. Only the application title needs a rebuilt image.

## Colors and fonts

[`custom.css`](https://github.com/suitenumerique/meet/blob/main/docs/examples/meet/custom.css) is a theme to edit in place, with a teal brand color. Download it; on Docker Compose, from `~/docker/meet`:

```bash
RAW="https://raw.githubusercontent.com/suitenumerique/meet/refs/heads/main"
curl -fsSL -O $RAW/docs/examples/meet/custom.css
```

### What to override

Meet's colors come from the [La Suite UI kit](https://github.com/suitenumerique/ui-kit). Components read contextual tokens, named after what they paint, such as `--colors-background-semantic-brand-primary` for the main buttons. Each one points at a step of a palette, such as `--colors-brand-550`, on light surfaces and in the dark room alike. Override the palette and every contextual token follows.

For your brand color, override the whole brand scale, `--colors-brand-050` to `--colors-brand-950`. Keep each step about as light as the default one: contrast was checked against those, and `--colors-brand-550` carries white text. The teal of `custom.css` has the luminance of the default blue at every step.

The palettes and fonts, generated from the kit in [`src/frontend/src/styles/theme/ui-kit/colors.ts`](https://github.com/suitenumerique/meet/blob/main/src/frontend/src/styles/theme/ui-kit/colors.ts):

| Palette | Purpose | Variables |
|---|---|---|
| Brand | Buttons, links, selection, focus ring | `--colors-brand-050` to `--colors-brand-950` |
| Gray | Text, surfaces, borders, the room | `--colors-gray-000` to `--colors-gray-1000` |
| Info, success, warning, error | States, destructive actions | `--colors-error-050` to `--colors-error-950`, and so on |
| Font sans | Main UI font | `--fonts-sans` |
| Font serif | Alternate or reading font | `--fonts-serif` |
| Font mono | Code or technical font | `--fonts-mono` |

To change one role without its palette, override its contextual token, listed in [`contextuals.ts`](https://github.com/suitenumerique/meet/blob/main/src/frontend/src/styles/theme/ui-kit/contextuals.ts). Contextual tokens are declared again in each `data-theme` scope, with a light and a dark value: set yours in the scopes too. For the color of brand texts and links, here the 700 and 050 steps of the teal of `custom.css`:

```css title="custom.css"
:root,
[data-theme='light'] {
  --colors-content-semantic-brand-primary: #025049;
}

[data-theme='dark'] {
  --colors-content-semantic-brand-primary: #e5f4f1;
}
```

#### Coming from the former tokens

The tokens of Meet's earlier releases are gone. A theme that still sets them changes nothing:

| Former variables | Now |
|---|---|
| `--colors-primary-50` to `--colors-primary-950`, `--colors-primary-action` | `--colors-brand-050` to `--colors-brand-950`. The main buttons use `--colors-brand-550` |
| `--colors-primary`, `--colors-primary-hover`, `-active`, `-text`, `-subtle`, `-subtle-text`, `-warm` | The brand scale, or a contextual token such as `--colors-background-semantic-brand-primary` |
| `--colors-primary-dark-*` | No separate scale: the room uses `--colors-brand-*` and `--colors-gray-*` |
| `--colors-greyscale-*` | `--colors-gray-*` |
| `--colors-danger*` | `--colors-error-*` |
| `--colors-success*`, `--colors-warning*` | `--colors-success-*`, `--colors-warning-*` |
| `--colors-alert*` | `--colors-brand-*` and `--colors-error-*` |

`--colors-gray-*`, `--colors-error-*` and the other palette names that existed before now hold the colors of the kit, on its steps: `050`, or `000` for gray, is the lightest. Check the values a theme sets on them.

In `custom.css`, put your colors in place of the teal ones. For a custom font, add its `@import` line at the top of the file and name it in `--fonts-sans`, inside `:root`:

```css title="custom.css"
@import url(https://fonts.bunny.net/css?family=Roboto:wght@400;700&display=swap);

:root {
  --fonts-sans: 'Roboto', ui-sans-serif, system-ui, sans-serif;
}
```

### Load your CSS file

Set [`FRONTEND_CUSTOM_CSS_URL`](../../reference/env-variables.md#FRONTEND_CUSTOM_CSS_URL), on the **backend** container, to your CSS file's URL. To serve the file from the frontend container, mount it into `/usr/share/nginx/html` and set the variable to its path:

=== "Docker Compose"

    Uncomment the `custom.css` line in the `frontend` service's `volumes:` of `compose.yml`, and [`FRONTEND_CUSTOM_CSS_URL`](../../reference/env-variables.md#FRONTEND_CUSTOM_CSS_URL) in `env.d/common`:

    ```bash
    docker compose up -d --force-recreate frontend backend
    ```

=== "Kubernetes"

    Store the file in a ConfigMap:

    ```bash
    kubectl -n meet create configmap meet-custom-css --from-file=custom.css
    ```

    Then, in your `values.yaml`, uncomment `FRONTEND_CUSTOM_CSS_URL` in `backend.envVars`, and under `frontend` uncomment `extraVolumes`, `extraVolumeMounts` and their `custom-css` entries.

## Custom assets (logo, images)

Mount your own file over a built-in one in the frontend container, under `/usr/share/nginx/html/assets`. The landing page carousel shows `1.png` to `3.png`; the recording and transcription panels show `3.png` and `4.png`, and the recording download page `4.png`, all four under `assets/intro-slider/`.

> [!WARNING]
> Provide each illustration in **both formats** to benefit from WebP. Browsers supporting WebP load the `.webp` file
> first, the `.png` one being the fallback.
>
> - If you override a `.png` while the default `.webp` remains, most of your users keep seeing the default
>   illustration instead of yours.
> - If the `.webp` file is missing from your mount altogether, for instance when you mount a directory containing only
>   `.png` files, the frontend falls back to your `.png` file, at the cost of a failed request and without the benefit
>   of WebP.

You can generate the WebP version of an illustration with [cwebp](https://developers.google.com/speed/webp/docs/cwebp):

```bash
cwebp -q 90 -m 6 1.png -o 1.webp
```

The favicon is six files directly under `/usr/share/nginx/html`:

- `favicon.ico`
- `favicon-16x16.png` and `favicon-32x32.png`
- `apple-touch-icon.png`
- `android-chrome-192x192.png` and `android-chrome-512x512.png`

Mount each file, or `assets/intro-slider/` whole with its four images, never the whole `assets/` directory: that would hide the compiled JS and CSS bundles and break the app.

=== "Docker Compose"

    Put your files in `~/docker/meet/custom-assets/`, then uncomment their two lines in the `frontend` service's `volumes:` of `compose.yml`, for `logo.svg` and for `intro-slider/`.

=== "Kubernetes"

    Store the files in a ConfigMap. Each `--from-file` names the key the mount's `subPath` refers to:

    ```bash
    kubectl -n meet create configmap meet-custom-assets \
      --from-file=logo.svg=./custom-assets/logo.svg \
      --from-file=intro-slider-1.png=./custom-assets/intro-slider/1.png
    ```

    Then, under `frontend` in your `values.yaml`, uncomment `extraVolumes`, `extraVolumeMounts` and their `custom-assets` entries, which mount the two keys above. Each further key takes one more mount.

## Build-time theming

The `VITE_APP_TITLE` build argument sets the browser tab's title and the installed app's name; without it the title is empty. Build the frontend image from the repository root:

```bash
docker build \
  -f src/frontend/Dockerfile \
  --target frontend-production \
  --build-arg VITE_APP_TITLE="My Custom Meet" \
  -t my-org/meet-frontend:latest .
```

## Footer

The only footer is the French government one, shown with [`FRONTEND_USE_FRENCH_GOV_FOOTER`](../../reference/env-variables.md#FRONTEND_USE_FRENCH_GOV_FOOTER)`=True`.
