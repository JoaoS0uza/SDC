# ============================================================
#  models.py
#  Schemas Pydantic para validação de dados
# ============================================================

from pydantic import BaseModel, Field
from typing import Optional, List
from datetime import datetime


class PortalUserRequest(BaseModel):
    """Cadastro/edição de acesso ao portal de tratativas (admin)."""
    username: str
    role: str = "setor"
    sectors: str = ""


class ReindexRequest(BaseModel):
    """Escopo opcional de reindexação por ano (None/vazio = todos)."""
    years: Optional[List[str]] = None


class SearchRequest(BaseModel):
    query: str = Field(..., min_length=1, max_length=200)
    search_type: str = Field(default="supplier", pattern="^(supplier|material|order)$")
    limit: int = Field(default=500, ge=1, le=1000)


class SearchResult(BaseModel):
    supplier: str
    folder_name: str
    pc_number: str
    year: str
    full_path: str
    material: str = ""


class FollowUpRecord(BaseModel):
    pc_number: str
    supplier: Optional[str] = ""
    item_description: Optional[str] = ""
    requested_sector: Optional[str] = ""
    pc_date: Optional[str] = ""
    excel_status: Optional[str] = ""
    billing_type: Optional[str] = ""
    fu_status: Optional[str] = "Pendente"
    promised_date: Optional[str] = ""
    reminder_date: Optional[str] = ""
    last_user: Optional[str] = ""
    last_update: Optional[str] = ""


class FollowUpHistoryEntry(BaseModel):
    pc_number: str
    user_windows: str
    fu_status: str
    observation: str
    promised_date: Optional[str] = ""
    reminder_date: Optional[str] = ""
    created_at: Optional[str] = ""


class FollowUpAddRequest(BaseModel):
    pc_number: str
    user_windows: str
    status: str
    observation: str
    promised_date: Optional[str] = ""
    reminder_date: Optional[str] = ""


class SyncResult(BaseModel):
    success: bool
    processed_count: int = 0
    message: str = ""
    sheet_used: Optional[str] = ""


class UserPermission(BaseModel):
    windows_user: str
    role: str = "user"  # admin ou user
    created_at: Optional[str] = ""


class HealthCheck(BaseModel):
    status: str
    version: str = "2.0.0"
    database: str
    indexed_orders: int = 0
    indexing: dict = {}
    server_time: str
    years: List[str] = []


class ServerConfig(BaseModel):
    server_ip: str
    port: int = 8000
    version: str = "2.0.0"
    last_updated: str

class AdminPasswordRequest(BaseModel):
    """Troca/definição da senha de admin (ações destrutivas)."""
    current_password: str = ""
    new_password: str


class AdminDeleteFollowupsRequest(BaseModel):
    """Exclusão de follow-ups. pc_number vazio = apagar todos."""
    password: str
    pc_number: str = ""


class UpdateReportRequest(BaseModel):
    """Relatório de atualização enviado pelo cliente após tentar atualizar."""
    version: str                      # versão que o cliente tentou instalar
    result: str                       # "downloaded" | "launched" | "failed" | "declined"
    detail: str = ""
    client_version: str = ""          # versão que o cliente tinha antes


class FeedbackRequest(BaseModel):
    """Feedback/suporte enviado pelo client; servidor envia e-mail
    anônimo ao responsável."""
    category: str  # elogio | problema | sugestão | suporte
    message: str
    allow_contact: bool = False
