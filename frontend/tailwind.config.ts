import type { Config } from "tailwindcss";

const config: Config = {
  content: [
    "./src/pages/**/*.{js,ts,jsx,tsx,mdx}",
    "./src/components/**/*.{js,ts,jsx,tsx,mdx}",
    "./src/app/**/*.{js,ts,jsx,tsx,mdx}",
  ],
  theme: {
    extend: {
      colors: {
        background: "#F5E9DA",
        foreground: "#3E2723",
        cream: "#F5E9DA",
        espresso: {
          DEFAULT: "#3E2723",
          70: "rgba(62, 39, 35, 0.7)",
          20: "rgba(62, 39, 35, 0.2)",
          10: "rgba(62, 39, 35, 0.1)",
        },
        primary: {
          DEFAULT: "#2E7D32",
          hover: "#256629",
          10: "rgba(46, 125, 50, 0.1)",
        },
        gold: {
          DEFAULT: "#C69C6D",
          hover: "#B88D5D",
          20: "rgba(198, 156, 109, 0.2)",
          10: "rgba(198, 156, 109, 0.1)",
        },
      },
      boxShadow: {
        card: "0 4px 6px -1px rgba(62, 39, 35, 0.1), 0 2px 4px -2px rgba(62, 39, 35, 0.1)",
        gold: "0 10px 15px -3px rgba(198, 156, 109, 0.3), 0 4px 6px -4px rgba(198, 156, 109, 0.3)",
      },
    },
  },
  plugins: [],
};

export default config;
