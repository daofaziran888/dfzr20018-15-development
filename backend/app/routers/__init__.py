"""业务路由汇总：专用巡田路由 + 通用资源路由按模块 key 分派。

注意：patrol 专用路由（/api/patrol/*）必须先于 resource 注册，
否则 /api/patrol/sheets 这类两段路径会被 /api/{module}/{entry_id} 抢先匹配。
"""
from app.routers import patrol, resource

ROUTERS = [patrol, resource]
