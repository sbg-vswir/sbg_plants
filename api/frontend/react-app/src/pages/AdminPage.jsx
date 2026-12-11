import React, { useState, useEffect } from 'react';
import {
  Container, Box, Typography, Button, Table, TableBody, TableCell,
  TableContainer, TableHead, TableRow, Paper, Chip, IconButton,
  Select, MenuItem, CircularProgress, Alert, TextField, FormGroup,
  FormControlLabel, Checkbox, Divider, Stack, useMediaQuery, useTheme,
  Drawer, Dialog, DialogTitle, DialogContent, DialogActions, Tooltip, InputAdornment,
} from '@mui/material';
import {
  Delete as DeleteIcon,
  GroupAdd as GroupAddIcon,
  PersonAdd as PersonAddIcon,
  LockReset as LockResetIcon,
  ContentCopy as CopyIcon,
  Autorenew as GenerateIcon,
} from '@mui/icons-material';
import Navbar from '../components/Navbar';
import { useIsAdmin } from '../hooks/useIsAdmin';
import { adminApi } from '../utils/api';

const ALL_GROUPS = ['users', 'admins', 'superadmins'];

const PASSWORD_REQUIREMENTS = [
  'Minimum 8 characters',
  'At least one uppercase letter (A–Z)',
  'At least one lowercase letter (a–z)',
  'At least one number (0–9)',
  'At least one special character (e.g. !@#$%^&*)',
];

const EMPTY_FORM = { username: '', email: '', temporaryPassword: '', groups: ['users'] };

// Random temporary password meeting the pool policy: 14 chars with at least
// one upper, lower, digit and symbol (ambiguous characters like O/0/l/1 left out).
function generateTempPassword(length = 14) {
  const sets = ['ABCDEFGHJKLMNPQRSTUVWXYZ', 'abcdefghijkmnpqrstuvwxyz', '23456789', '!@#$%^&*?'];
  const all = sets.join('');
  const rand = n => { const a = new Uint32Array(1); crypto.getRandomValues(a); return a[0] % n; };
  const chars = sets.map(s => s[rand(s.length)]);
  while (chars.length < length) chars.push(all[rand(all.length)]);
  for (let i = chars.length - 1; i > 0; i--) { const j = rand(i + 1); [chars[i], chars[j]] = [chars[j], chars[i]]; }
  return chars.join('');
}

function ResetPasswordDialog({ user, onClose, onDone }) {
  const [password, setPassword] = useState(() => generateTempPassword());
  const [saving, setSaving]     = useState(false);
  const [error, setError]       = useState('');
  const [done, setDone]         = useState(false);
  const [copied, setCopied]     = useState(false);

  async function handleReset() {
    setSaving(true);
    setError('');
    try {
      await adminApi.resetPassword(user.username, password);
      setDone(true);
      onDone(user.username);
    } catch (err) {
      setError(err.response?.data?.message || err.message);
    } finally {
      setSaving(false);
    }
  }

  function copy() {
    navigator.clipboard?.writeText(password).then(() => { setCopied(true); setTimeout(() => setCopied(false), 1500); });
  }

  return (
    <Dialog open onClose={onClose} maxWidth="xs" fullWidth>
      <DialogTitle>Reset password: {user.username}</DialogTitle>
      <DialogContent>
        <Stack spacing={2} sx={{ mt: 0.5 }}>
          {error && <Alert severity="error">{error}</Alert>}
          {done ? (
            <Alert severity="success">
              Temporary password set. Send it to {user.email || user.username}; they'll be asked to
              choose a new password when they next sign in. No email is sent automatically.
            </Alert>
          ) : (
            <Typography variant="body2" color="text.secondary">
              Their current password stops working right away. They sign in with this temporary
              password and must then choose a new one.
            </Typography>
          )}
          <TextField
            label="Temporary password"
            size="small"
            fullWidth
            value={password}
            disabled={done}
            onChange={e => setPassword(e.target.value)}
            inputProps={{ style: { fontFamily: 'monospace' } }}
            InputProps={{
              endAdornment: (
                <InputAdornment position="end">
                  {!done && (
                    <Tooltip title="Generate another">
                      <IconButton size="small" onClick={() => setPassword(generateTempPassword())}><GenerateIcon fontSize="small" /></IconButton>
                    </Tooltip>
                  )}
                  <Tooltip title={copied ? 'Copied' : 'Copy'}>
                    <IconButton size="small" onClick={copy}><CopyIcon fontSize="small" /></IconButton>
                  </Tooltip>
                </InputAdornment>
              ),
            }}
          />
          {!done && (
            <Box sx={{ bgcolor: 'grey.50', border: '1px solid', borderColor: 'grey.200', borderRadius: 1, p: 1.5 }}>
              <Typography variant="caption" color="text.secondary" display="block" sx={{ mb: 0.5, fontWeight: 600 }}>
                Password requirements
              </Typography>
              {PASSWORD_REQUIREMENTS.map(req => (
                <Typography key={req} variant="caption" color="text.secondary" display="block">· {req}</Typography>
              ))}
            </Box>
          )}
        </Stack>
      </DialogContent>
      <DialogActions>
        <Button onClick={onClose}>{done ? 'Close' : 'Cancel'}</Button>
        {!done && (
          <Button variant="contained" color="warning" onClick={handleReset} disabled={saving || !password}>
            {saving ? 'Resetting…' : 'Reset password'}
          </Button>
        )}
      </DialogActions>
    </Dialog>
  );
}

function GroupCell({ user, isSuperAdmin, groupPickerUser, selectedGroup, setGroupPickerUser, setSelectedGroup, handleAddToGroup, handleRemoveFromGroup, getAvailableGroupsForUser, canRemoveGroup }) {
  const availableGroups = getAvailableGroupsForUser(user);
  return (
    <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 0.5, alignItems: 'center' }}>
      {user.groups.map(g => (
        <Chip
          key={g}
          label={g}
          size="small"
          color="primary"
          variant="outlined"
          onDelete={canRemoveGroup(g) ? () => handleRemoveFromGroup(user.username, g) : undefined}
        />
      ))}
      {availableGroups.length > 0 && (
        groupPickerUser === user.username ? (
          <Box sx={{ display: 'flex', gap: 0.5, alignItems: 'center', flexWrap: 'wrap' }}>
            <Select
              size="small"
              value={selectedGroup}
              onChange={e => setSelectedGroup(e.target.value)}
              sx={{ fontSize: 12, height: 28 }}
            >
              {availableGroups.map(g => (
                <MenuItem key={g} value={g} sx={{ fontSize: 12 }}>{g}</MenuItem>
              ))}
            </Select>
            <Button
              size="small"
              variant="contained"
              sx={{ height: 28, fontSize: 11, minWidth: 'unset', px: 1.5 }}
              onClick={() => handleAddToGroup(user.username, selectedGroup)}
            >
              Add
            </Button>
            <IconButton size="small" onClick={() => { setGroupPickerUser(null); setSelectedGroup(''); }}>
              ✕
            </IconButton>
          </Box>
        ) : (
          <Chip
            label="+ group"
            size="small"
            variant="outlined"
            icon={<GroupAddIcon />}
            onClick={() => { setGroupPickerUser(user.username); setSelectedGroup(availableGroups[0]); }}
            sx={{ cursor: 'pointer', borderStyle: 'dashed' }}
          />
        )
      )}
    </Box>
  );
}

function AdminPage() {
  const { isAdmin, isSuperAdmin } = useIsAdmin();
  const theme = useTheme();
  const isMobile = useMediaQuery(theme.breakpoints.down('md'));

  const [users, setUsers]     = useState([]);
  const [loading, setLoading] = useState(false);
  const [error, setError]     = useState('');

  const [groupPickerUser, setGroupPickerUser] = useState(null);
  const [selectedGroup, setSelectedGroup]     = useState('');

  const [showCreate, setShowCreate]       = useState(false);
  const [form, setForm]                   = useState(EMPTY_FORM);
  const [formError, setFormError]         = useState('');
  const [creating, setCreating]           = useState(false);
  const [createSuccess, setCreateSuccess] = useState('');
  const [resetUser, setResetUser]         = useState(null);

  // Admins reset regular users; only superadmins can reset admins/superadmins
  // (enforced in the backend too).
  const canResetPassword = user =>
    isSuperAdmin || !user.groups.some(g => g === 'admins' || g === 'superadmins');

  function markForceChange(username) {
    setUsers(u => u.map(x => x.username === username ? { ...x, status: 'FORCE_CHANGE_PASSWORD' } : x));
  }

  function actionButtons(user) {
    return (
      <>
        {canResetPassword(user) && (
          <Tooltip title="Reset password">
            <IconButton size="small" onClick={() => setResetUser(user)}>
              <LockResetIcon fontSize="small" />
            </IconButton>
          </Tooltip>
        )}
        {isSuperAdmin && (
          <Tooltip title="Delete user">
            <IconButton size="small" color="error" onClick={() => handleDeleteUser(user.username)}>
              <DeleteIcon fontSize="small" />
            </IconButton>
          </Tooltip>
        )}
      </>
    );
  }

  useEffect(() => { loadUsers(); }, []);

  async function loadUsers() {
    setLoading(true);
    setError('');
    try {
      setUsers(await adminApi.listUsers());
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }

  async function handleDeleteUser(username) {
    if (!window.confirm(`Delete ${username}? This cannot be undone.`)) return;
    try {
      await adminApi.deleteUser(username);
      setUsers(u => u.filter(x => x.username !== username));
    } catch (err) {
      setError(err.message);
    }
  }

  async function handleAddToGroup(username, group) {
    try {
      await adminApi.addToGroup(username, group);
      setUsers(u => u.map(x =>
        x.username === username ? { ...x, groups: [...x.groups, group] } : x
      ));
      setGroupPickerUser(null);
      setSelectedGroup('');
    } catch (err) {
      setError(err.message);
    }
  }

  async function handleRemoveFromGroup(username, group) {
    try {
      await adminApi.removeFromGroup(username, group);
      setUsers(u => u.map(x =>
        x.username === username ? { ...x, groups: x.groups.filter(g => g !== group) } : x
      ));
    } catch (err) {
      setError(err.message);
    }
  }

  async function handleCreateUser() {
    if (!form.username || !form.email || !form.temporaryPassword) {
      setFormError('All fields are required.');
      return;
    }
    setCreating(true);
    setFormError('');
    setCreateSuccess('');
    try {
      await adminApi.createUser(form);
      setCreateSuccess(`User "${form.username}" created successfully.`);
      setForm(EMPTY_FORM);
      loadUsers();
    } catch (err) {
      setFormError(err.message);
    } finally {
      setCreating(false);
    }
  }

  function getAvailableGroupsForUser(user) {
    const notYetAssigned = ALL_GROUPS.filter(g => !user.groups.includes(g));
    return isSuperAdmin ? notYetAssigned : notYetAssigned.filter(g => g !== 'superadmins');
  }

  function canRemoveGroup(group) {
    return isSuperAdmin || group !== 'superadmins';
  }

  const groupCellProps = { isSuperAdmin, groupPickerUser, selectedGroup, setGroupPickerUser, setSelectedGroup, handleAddToGroup, handleRemoveFromGroup, getAvailableGroupsForUser, canRemoveGroup };

  return (
    <Box sx={{ flexGrow: 1 }}>
      <Navbar />
      <Container maxWidth="xl" sx={{ mt: 4, mb: 4 }}>
        <Stack direction={{ xs: 'column', lg: 'row' }} spacing={4} alignItems="flex-start">

          {/* ── User table / cards ─────────────────────────────────────────── */}
          <Box sx={{ flex: 1, minWidth: 0, width: '100%' }}>
            <Stack direction="row" justifyContent="space-between" alignItems="center" sx={{ mb: 2 }}>
              <Typography variant="h5">User Management</Typography>
              {isAdmin && (
                <Button
                  variant="contained"
                  size="small"
                  startIcon={<PersonAddIcon />}
                  onClick={() => { setShowCreate(s => !s); setFormError(''); setCreateSuccess(''); }}
                >
                  {showCreate ? 'Cancel' : 'Add User'}
                </Button>
              )}
            </Stack>

            {error && <Alert severity="error" sx={{ mb: 2 }}>{error}</Alert>}

            {loading ? (
              <Box sx={{ display: 'flex', justifyContent: 'center', py: 6 }}>
                <CircularProgress />
              </Box>
            ) : isMobile ? (
              /* ── Mobile: card list ── */
              <Stack spacing={1.5}>
                {users.map(user => (
                  <Paper key={user.username} variant="outlined" sx={{ p: 2 }}>
                    <Stack direction="row" justifyContent="space-between" alignItems="flex-start" sx={{ mb: 0.5 }}>
                      <Typography variant="subtitle2" fontWeight={600} sx={{ wordBreak: 'break-word', minWidth: 0, flex: 1, mr: 1 }}>
                        {user.username}
                      </Typography>
                      <Stack direction="row" spacing={0.5} alignItems="center" sx={{ ml: 1, flexShrink: 0 }}>
                        <Chip
                          label={user.status}
                          size="small"
                          color={
                            user.status === 'CONFIRMED' ? 'success' :
                            user.status === 'FORCE_CHANGE_PASSWORD' ? 'warning' : 'default'
                          }
                        />
                        {isAdmin && actionButtons(user)}
                      </Stack>
                    </Stack>
                    <Typography variant="caption" color="text.secondary" sx={{ display: 'block', mb: 1 }}>
                      {user.email}
                    </Typography>
                    <GroupCell user={user} {...groupCellProps} />
                  </Paper>
                ))}
              </Stack>
            ) : (
              /* ── Desktop: table ── */
              <TableContainer component={Paper} variant="outlined">
                <Table size="small">
                  <TableHead>
                    <TableRow sx={{ backgroundColor: 'grey.50' }}>
                      <TableCell><strong>Username</strong></TableCell>
                      <TableCell><strong>Email</strong></TableCell>
                      <TableCell><strong>Status</strong></TableCell>
                      <TableCell><strong>Groups</strong></TableCell>
                      {isAdmin && <TableCell align="right"><strong>Actions</strong></TableCell>}
                    </TableRow>
                  </TableHead>
                  <TableBody>
                    {users.map(user => (
                      <TableRow key={user.username} hover>
                        <TableCell>{user.username}</TableCell>
                        <TableCell>{user.email}</TableCell>
                        <TableCell>
                          <Chip
                            label={user.status}
                            size="small"
                            color={
                              user.status === 'CONFIRMED' ? 'success' :
                              user.status === 'FORCE_CHANGE_PASSWORD' ? 'warning' : 'default'
                            }
                          />
                        </TableCell>
                        <TableCell>
                          <GroupCell user={user} {...groupCellProps} />
                        </TableCell>
                        {isAdmin && (
                          <TableCell align="right" sx={{ whiteSpace: 'nowrap' }}>
                            {actionButtons(user)}
                          </TableCell>
                        )}
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
              </TableContainer>
            )}
          </Box>

          {resetUser && (
            <ResetPasswordDialog
              user={resetUser}
              onClose={() => setResetUser(null)}
              onDone={markForceChange}
            />
          )}

          {/* ── Create user panel — bottom drawer ── */}
          {isAdmin && (
            <Drawer
              anchor="bottom"
              open={showCreate}
              onClose={() => { setShowCreate(false); setFormError(''); setCreateSuccess(''); }}
              PaperProps={{ sx: { borderRadius: 3, p: 3, maxHeight: '90vh', overflowY: 'auto', maxWidth: 480, mx: 'auto', width: '100%', mb: 2 } }}
            >
              <Typography variant="h6" sx={{ mb: 2 }}>Create New User</Typography>
              <Stack spacing={2}>
                {formError     && <Alert severity="error">{formError}</Alert>}
                {createSuccess && <Alert severity="success">{createSuccess}</Alert>}
                <TextField label="Username" size="small" fullWidth value={form.username}
                  onChange={e => setForm(f => ({ ...f, username: e.target.value }))} />
                <TextField label="Email" type="email" size="small" fullWidth value={form.email}
                  onChange={e => setForm(f => ({ ...f, email: e.target.value }))} />
                <TextField label="Temporary Password" type="password" size="small" fullWidth value={form.temporaryPassword}
                  onChange={e => setForm(f => ({ ...f, temporaryPassword: e.target.value }))} />
                <Box sx={{ bgcolor: 'grey.50', border: '1px solid', borderColor: 'grey.200', borderRadius: 1, p: 1.5 }}>
                  <Typography variant="caption" color="text.secondary" display="block" sx={{ mb: 0.5, fontWeight: 600 }}>
                    Password requirements
                  </Typography>
                  {PASSWORD_REQUIREMENTS.map(req => (
                    <Typography key={req} variant="caption" color="text.secondary" display="block">· {req}</Typography>
                  ))}
                </Box>
                <Divider />
                <FormGroup>
                  <Typography variant="caption" color="text.secondary" sx={{ mb: 0.5 }}>Groups</Typography>
                  {ALL_GROUPS.map(g => (
                    <FormControlLabel key={g} label={g}
                      control={
                        <Checkbox size="small" checked={form.groups.includes(g)}
                          onChange={e => setForm(f => ({
                            ...f,
                            groups: e.target.checked ? [...f.groups, g] : f.groups.filter(x => x !== g)
                          }))}
                        />
                      }
                    />
                  ))}
                </FormGroup>
                <Button variant="contained" onClick={handleCreateUser} disabled={creating} fullWidth>
                  {creating ? 'Creating...' : 'Create User'}
                </Button>
              </Stack>
            </Drawer>
          )}

        </Stack>
      </Container>
    </Box>
  );
}

export default AdminPage;
