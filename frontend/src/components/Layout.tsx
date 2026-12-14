import CampaignIcon from '@mui/icons-material/Campaign'
import DashboardIcon from '@mui/icons-material/Dashboard'
import FactCheckIcon from '@mui/icons-material/FactCheck'
import GroupsIcon from '@mui/icons-material/Groups'
import InventoryIcon from '@mui/icons-material/Inventory2'
import LogoutIcon from '@mui/icons-material/Logout'
import AutoGraphIcon from '@mui/icons-material/AutoGraph'
import SellIcon from '@mui/icons-material/Sell'
import SettingsIcon from '@mui/icons-material/Settings'
import ShowChartIcon from '@mui/icons-material/ShowChart'
import UploadFileIcon from '@mui/icons-material/UploadFile'
import {
  AppBar, Avatar, Box, Chip, CircularProgress, Drawer, IconButton, List, ListItemButton, ListItemIcon, ListItemText,
  ListSubheader, Toolbar, Tooltip, Typography,
} from '@mui/material'
import { Suspense, type ReactElement } from 'react'
import { Link as RouterLink, Outlet, useLocation } from 'react-router-dom'
import { useAuth } from '../auth'
import { navFor, type NavKey } from '../nav'

const WIDTH = 232
const ICONS: Record<NavKey, ReactElement> = {
  dashboard: <DashboardIcon />, planner: <AutoGraphIcon />, campaigns: <CampaignIcon />, forecast: <ShowChartIcon />,
  segments: <GroupsIcon />, inventory: <InventoryIcon />, products: <SellIcon />, import: <UploadFileIcon />,
  'data-quality': <FactCheckIcon />, settings: <SettingsIcon />,
}

export default function Layout() {
  const { me, logout } = useAuth()
  const { pathname } = useLocation()
  const items = navFor(me?.role)
  const sections = [...new Set(items.map((i) => i.section))]
  return (
    <Box sx={{ display: 'flex' }}>
      <AppBar position="fixed" sx={{ zIndex: (t) => t.zIndex.drawer + 1 }}>
        <Toolbar>
          <AutoGraphIcon color="primary" sx={{ mr: 1 }} />
          <Typography variant="h6" sx={{ flexGrow: 1, fontWeight: 700 }}>
            Promotion Planner <Typography component="span" color="text.secondary" sx={{ fontWeight: 400 }}>· {me?.organization_name}</Typography>
          </Typography>
          <Chip size="small" color="primary" variant="outlined" label={me?.role} sx={{ mr: 1.5 }} />
          <Avatar sx={{ width: 30, height: 30, fontSize: 14, bgcolor: 'primary.main', mr: 1 }}>{me?.email[0].toUpperCase()}</Avatar>
          <Typography variant="body2" sx={{ mr: 1, display: { xs: 'none', md: 'block' } }}>{me?.email}</Typography>
          <Tooltip title="Sign out">
            <IconButton onClick={() => logout()} aria-label="Sign out"><LogoutIcon /></IconButton>
          </Tooltip>
        </Toolbar>
      </AppBar>
      <Drawer variant="permanent" sx={{ width: WIDTH, [`& .MuiDrawer-paper`]: { width: WIDTH, borderRight: '1px solid #e3e8ef' } }}>
        <Toolbar />
        <List component="nav" aria-label="main" dense sx={{ px: 1 }}>
          {sections.map((s) => (
            <Box key={s}>
              <ListSubheader disableSticky sx={{ lineHeight: '32px', mt: 1 }}>{s}</ListSubheader>
              {items.filter((n) => n.section === s).map((n) => (
                <ListItemButton
                  key={n.path}
                  component={RouterLink}
                  to={n.path}
                  selected={n.path === '/' ? pathname === '/' : pathname.startsWith(n.path)}
                  sx={{ borderRadius: 2, mb: 0.25 }}
                >
                  <ListItemIcon sx={{ minWidth: 36 }}>{ICONS[n.key]}</ListItemIcon>
                  <ListItemText primary={n.label} />
                </ListItemButton>
              ))}
            </Box>
          ))}
        </List>
      </Drawer>
      <Box component="main" sx={{ flexGrow: 1, p: 3, minWidth: 0, bgcolor: 'background.default', minHeight: '100vh' }}>
        <Toolbar />
        <Suspense fallback={<CircularProgress sx={{ m: 4 }} />}>
          <Outlet />
        </Suspense>
      </Box>
    </Box>
  )
}
