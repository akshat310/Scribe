/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        ink: { 50: "#f4f6fa", 100: "#e6ebf3", 200: "#c9d3e3", 600: "#3b5680", 700: "#2c4468", 800: "#1f3a5f", 900: "#162a45" },
      },
    },
  },
  plugins: [],
};
