const path = require("node:path");
const webpack = require("webpack");
const CopyWebpackPlugin = require("copy-webpack-plugin");
const HtmlWebpackPlugin = require("html-webpack-plugin");
const htmlWebpackInjectAttributesPlugin = require("html-webpack-inject-attributes-plugin");

const { version } = require("./package.json");
const manifestTemplate = require("./manifest.template.json");
const {
  readBuildConfig,
  renderLocaleMessages,
  renderManifest,
} = require("./scripts/manifest");

const LANGUAGES = ["fr", "en", "de"];

// No transpilation: everything here only ever runs in Thunderbird 140+.

const json = (value) => `${JSON.stringify(value, null, 2)}\n`;

// The add-on itself, laid out in dist/extension exactly as it is zipped into
// the .xpi: background script, privileged Experiment, manifest and icons.
function extensionConfig(buildConfig) {
  return {
    name: "extension",
    devtool: false,
    entry: { background: "./src/background/background.js" },
    output: {
      path: path.resolve(__dirname, "dist/extension"),
      filename: "[name].js",
      clean: true,
    },
    // Keep the shipped code readable for whoever reviews the .xpi.
    optimization: { minimize: false },
    plugins: [
      new webpack.DefinePlugin({
        "process.env.THUNDERBIRD_BASE_URL": JSON.stringify(buildConfig.baseUrl),
        "process.env.THUNDERBIRD_APP_NAME": JSON.stringify(buildConfig.appName),
        "process.env.THUNDERBIRD_ENABLE_SOURCE_TRACKING": JSON.stringify(
          String(buildConfig.enableSourceTracking),
        ),
      }),
      new CopyWebpackPlugin({
        patterns: [
          { from: "experiments", to: "experiments" },
          { from: "assets/icon-*.png", to: "assets/[name][ext]" },
          {
            from: "manifest.template.json",
            to: "manifest.json",
            transform: () =>
              json(renderManifest(manifestTemplate, buildConfig, version)),
          },
          ...LANGUAGES.map((language) => ({
            from: `src/locales/${language}/translation.json`,
            to: `_locales/${language}/messages.json`,
            transform: (content) =>
              json(renderLocaleMessages(JSON.parse(content), buildConfig)),
          })),
        ],
      }),
    ],
  };
}

// The two pages the sign-in popup goes through, served by the Meet
// deployment under /addons/thunderbird/ (see docker/dinum-frontend).
function webConfig() {
  const page = (name) =>
    new HtmlWebpackPlugin({
      filename: `${name}.html`,
      template: `./src/${name}/${name}.html`,
      chunks: [name],
      scriptLoading: "defer",
      // nginx swaps the placeholder for a per-request nonce, see the
      // Content-Security-Policy it sends with these pages.
      attributes: { nonce: "NONCE_PLACEHOLDER" },
    });

  return {
    name: "web",
    // nginx only serves the pages, their scripts and their style sheet.
    devtool: false,
    entry: {
      transit: "./src/transit/transit.js",
      success: "./src/success/success.js",
    },
    output: {
      path: path.resolve(__dirname, "dist/web"),
      publicPath: "/addons/thunderbird/",
      // Everything but the pages themselves goes to assets/, which nginx
      // serves with a long cache lifetime, hence the content hashes.
      filename: "assets/[name].[contenthash].js",
      clean: true,
    },
    module: {
      rules: [
        {
          test: /\.html$/,
          exclude: /node_modules/,
          use: {
            loader: "html-loader",
            options: {
              sources: {
                // config.js is written per deployment, not bundled.
                urlFilter: (attribute, value) => !value.includes("config.js"),
              },
            },
          },
        },
        {
          test: /\.css$/,
          type: "asset/resource",
          generator: { filename: "assets/[name].[contenthash][ext]" },
        },
      ],
    },
    plugins: [
      new webpack.DefinePlugin({
        // These pages take their settings at runtime, see src/common/index.js.
        "process.env.THUNDERBIRD_BASE_URL": JSON.stringify(""),
        "process.env.THUNDERBIRD_APP_NAME": JSON.stringify(""),
        "process.env.THUNDERBIRD_ENABLE_SOURCE_TRACKING": JSON.stringify(""),
      }),
      page("transit"),
      page("success"),
      new htmlWebpackInjectAttributesPlugin(),
      new CopyWebpackPlugin({
        patterns: [{ from: "src/web/config.js", to: "config.js" }],
      }),
    ],
  };
}

function configs() {
  return [extensionConfig(readBuildConfig()), webConfig()];
}

module.exports = configs;
