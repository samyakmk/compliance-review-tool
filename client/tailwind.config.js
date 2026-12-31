export default {
  content: ['./index.html', './src/**/*.{ts,tsx}'],
  theme: {
    extend: {
      colors: {
        canvas: '#f5f7f9',
        ink: '#18242d',
        muted: '#52636f',
        line: '#dce4e9',
        brand: {
          50: '#e9f7f1',
          100: '#d4efe3',
          300: '#8ce2bb',
          700: '#11634c',
          800: '#0d503e',
          950: '#102921',
        },
        rail: '#101f29',
      },
      fontFamily: {
        sans: ['Manrope Variable', 'system-ui', 'sans-serif'],
      },
      boxShadow: {
        panel: '0 1px 2px rgb(16 31 41 / 0.04)',
      },
    },
  },
}
