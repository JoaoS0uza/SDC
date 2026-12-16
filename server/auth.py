# ============================================================
#  auth.py
#  Autenticação simples baseada no login Windows
# ============================================================

from fastapi import Header, HTTPException, Depends
from typing import Optional
from .database import check_user_access, add_admin_user


async def get_current_user(x_windows_user: Optional[str] = Header(None)):
    """Dependency do FastAPI que valida o usuário via header.
    
    O cliente PowerShell envia o header 'X-Windows-User' com o valor de $env:USERNAME.
    """
    if not x_windows_user:
        raise HTTPException(status_code=401, detail="Header X-Windows-User ausente")
    
    result = check_user_access(x_windows_user)
    if not result.get("success"):
        raise HTTPException(status_code=403, detail="Usuário não autorizado")
    
    return result


async def require_admin(x_windows_user: Optional[str] = Header(None)):
    """Dependency que exige role 'admin'."""
    user = await get_current_user(x_windows_user)
    if user.get("role") != "admin":
        raise HTTPException(status_code=403, detail="Requer permissão de administrador")
    return user