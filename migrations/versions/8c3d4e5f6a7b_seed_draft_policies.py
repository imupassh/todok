"""seed short development policy drafts

Revision ID: 8c3d4e5f6a7b
Revises: 7b2c3d4e5f6a
Create Date: 2026-11-30
"""

from alembic import op
import sqlalchemy as sa
from datetime import datetime, timezone

revision = "8c3d4e5f6a7b"
down_revision = "7b2c3d4e5f6a"
branch_labels = None
depends_on = None


POLICIES = (
    (
        "TERMS",
        "서비스 이용약관 (개발용 임시 초안)",
        "토독은 회원이 문장을 낭독해 공유하고, 음성 편지를 주고받을 수 있는 서비스입니다. 가입과 이용은 만 14세 이상을 대상으로 합니다.\n\n회원은 본인 계정을 안전하게 관리하고, 타인의 권리·안전을 해치는 내용이나 불법 정보, 광고, 타인의 개인정보를 게시하지 않아야 합니다.\n\n토독은 서비스 운영과 안전을 위해 게시된 글과 음성을 검토할 수 있으며, 운영 기준에 어긋나는 콘텐츠를 제한하거나 삭제할 수 있습니다. 주요 서비스 변경은 앱을 통해 안내합니다.",
        True,
    ),
    (
        "PRIVACY",
        "개인정보 처리 안내 (개발용 임시 초안)",
        "토독은 로그인과 서비스 제공을 위해 카카오 회원 식별자, 닉네임, 프로필 이미지 코드, 약관 동의 기록을 처리합니다. 음성 낭독·편지 기능을 사용하면 음성 파일과 음성 인식 결과를 처리하며, 알림을 켜면 푸시 토큰을 처리합니다.\n\n이 정보는 계정 인증, 프로필 제공, 음성·편지 전달, 콘텐츠 안전 검토, 알림 발송에 사용합니다. 활성 계정 정보와 음성은 회원이 서비스를 이용하는 동안 보관합니다. 탈퇴하면 계정과 음성 등은 삭제 절차를 진행하며, 재가입 제재 확인을 위한 해시 식별자와 제재 기록은 필요한 기간 동안 보관할 수 있습니다.\n\n이 문서는 개발 확인용 요약입니다. 실제 처리 업체와 제3자 제공·처리 위탁 여부, 항목별 보유 기간, 이용자 권리 행사 방법, 개인정보 보호책임자 연락처 등 정식 공개에 필요한 내용을 아직 확정하지 않았습니다. 정식 공개 전 실제 운영에 맞는 문서로 교체해야 합니다.",
        True,
    ),
    (
        "MARKETING",
        "마케팅 알림 안내 (개발용 임시 초안)",
        "마케팅 알림에 동의하면 토독의 새 기능이나 서비스 소식을 푸시 알림으로 받을 수 있습니다. 이 동의는 선택 사항이며, 앱의 알림 설정에서 변경할 수 있습니다.",
        False,
    ),
)


def upgrade() -> None:
    policies = sa.table(
        "policies",
        sa.column("type", sa.String()),
        sa.column("version", sa.String()),
        sa.column("title", sa.String()),
        sa.column("content", sa.Text()),
        sa.column("is_required", sa.Boolean()),
        sa.column("is_current", sa.Boolean()),
        sa.column("effective_at", sa.DateTime(timezone=True)),
    )
    op.execute(sa.text("UPDATE policies SET is_current = FALSE WHERE is_current = TRUE"))
    op.bulk_insert(
        policies,
        [
            {
                "type": policy_type,
                "version": "0.1-draft",
                "title": title,
                "content": content,
                "is_required": is_required,
                "is_current": True,
                "effective_at": datetime.now(timezone.utc),
            }
            for policy_type, title, content, is_required in POLICIES
        ],
    )


def downgrade() -> None:
    op.execute(sa.text("""
        DELETE FROM consents
        WHERE policy_id IN (
            SELECT id FROM policies
            WHERE version = '0.1-draft' AND type IN ('TERMS','PRIVACY','MARKETING')
        )
    """))
    op.execute(sa.text("DELETE FROM policies WHERE version = '0.1-draft' AND type IN ('TERMS','PRIVACY','MARKETING')"))
