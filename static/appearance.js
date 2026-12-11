const form = document.querySelector("#appearance-form");
const palettes = JSON.parse(form.dataset.palettes);
const {primary, secondary, preset} = form.elements;
const rootStyle = document.documentElement.style;

function preview() {
  const values = {...palettes[preset.value], "--ts-accent": primary.value, "--theme-secondary": secondary.value};
  const neutral = values["color-scheme"] === "dark" ? "#ffffff" : "#000000";
  const relativeLuminance = [1, 3, 5].reduce((sum, index, channel) => {
    const intensity = parseInt(primary.value.slice(index, index + 2), 16) / 255;
    const linear = intensity <= .04045 ? intensity / 12.92 : ((intensity + .055) / 1.055) ** 2.4;
    return sum + linear * [.2126, .7152, .0722][channel];
  }, 0);
  values["--ts-on-accent"] = relativeLuminance > .179 ? "#000000" : "#ffffff";
  values["--theme-focus"] = `color-mix(in srgb, ${primary.value} 30%, ${neutral})`;
  values["--lightblue"] = `color-mix(in srgb, ${secondary.value} 32%, ${neutral})`;
  for (const [property, value] of Object.entries(values)) {
    rootStyle.setProperty(property, value);
  }
}

form.addEventListener("input", event => {
  if (event.target.name === "preset") {
    const theme = palettes[preset.value];
    primary.value = theme["--ts-accent"];
    secondary.value = theme["--theme-secondary"];
  }
  preview();
});
