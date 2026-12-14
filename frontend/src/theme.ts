import { createTheme } from '@mui/material'

export const theme = createTheme({
  palette: {
    primary: { main: '#1b64be' },
    secondary: { main: '#00a888' },
    background: { default: '#f5f7fa', paper: '#ffffff' },
    text: { primary: '#191919', secondary: '#666666' },
  },
  shape: { borderRadius: 10 },
  typography: {
    fontFamily: '"Inter", "Segoe UI", Roboto, Helvetica, Arial, sans-serif',
    h5: { fontWeight: 700 },
    h6: { fontWeight: 600, fontSize: '1.05rem' },
    button: { textTransform: 'none', fontWeight: 600 },
  },
  components: {
    MuiCard: { defaultProps: { variant: 'outlined' }, styleOverrides: { root: { borderColor: '#e3e8ef' } } },
    MuiTableCell: { styleOverrides: { head: { fontWeight: 600, color: '#555', backgroundColor: '#fafbfc' } } },
    MuiChip: { styleOverrides: { root: { fontWeight: 500 } } },
    MuiAppBar: { styleOverrides: { root: { backgroundColor: '#ffffff', color: '#191919', boxShadow: 'none', borderBottom: '1px solid #e3e8ef' } } },
  },
})
