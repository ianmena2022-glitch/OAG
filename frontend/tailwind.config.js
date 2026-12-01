/** @type {import('tailwindcss').Config} */
module.exports = {
  content: ['./src/renderer/**/*.{js,ts,jsx,tsx,html}'],
  theme: {
    extend: {
      colors: {
        oag: {
          dark: '#1E1665',
          blue: '#1E1665',
          light: '#F5F6F8',
          border: '#DDE1E7',
          text: '#1A1A2E',
          muted: '#6B7280',
          zebra: '#F1FBF9',
          success: '#2D7A4F',
          error: '#C0392B',
          warning: '#D97706',
          accent: '#17E8C4',
          teal: '#19F5CF',
        },
      },
      fontFamily: {
        sans: ['Inter', 'Calibri', 'system-ui', 'sans-serif'],
      },
    },
  },
  plugins: [],
}
