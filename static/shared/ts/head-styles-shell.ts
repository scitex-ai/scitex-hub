/**
 * Global <head> stylesheets, part 2 (after site-content-frame.css), bundled
 * by {% vite_css 'shared/head-styles-shell' %}. Order is cascade order.
 */
import "/static/shared/css/components/collapsible-panel.css";
import "/static/shared/css/components/collapsible-panel-compat.css";
import "/static/shared/css/components/module-mobile-collapse.css";
import "/static/shared/css/components/zen-mode.css";
import "/static/shared/css/components/product-tour.css";
import "/static/shared/css/components/cookie-consent.css";
import "/static/shared/css/components/global-ai-chat.css";
import "/static/shared/css/components/module-tab-bar.css";
import "/static/shared/css/components/workspace-sidebar.css";
import "/static/shared/css/components/workspace-sidebar-project.css";
import "/static/shared/css/components/workspace-sidebar-responsive.css";
import "/static/shared/css/components/workspace-layout.css";
import "/static/shared/css/components/workspace-chat.css";
import "/static/workspace_app/css/workspace-shell.css";
import "/static/shared/css/components/project-tree-ui.css";
import "/static/shared/css/components/taken-names.css";
import "/static/shared/css/components/files-in-and-out.css";
import "/static/shared/css/components/start-over.css";
import "/static/workspace_app/css/workspace-tabbar.css";
import "/static/workspace_app/css/workspace-chat-pane.css";
import "/static/workspace_app/css/workspace-chat-pane-mobile.css";
/* Free-message allowance + provider-error cards (card
 * hub-chat-free-daily-message-allowance-20260917). Its own file because
 * workspace-chat-pane.css is already at 467/512 lines. */
import "/static/shared/css/components/chat-allowance.css";
import "/static/shared/css/components/page-capabilities.css";
import "/static/shared/css/components/workspace-chat-embed.css";
/* The AI line and its switcher (hub template chat/partials/assistant_status.html). */
import "/static/shared/css/components/assistant-status.css";
/* How much context the AI used (chat/partials/context_usage.html). */
import "/static/shared/css/components/context-usage.css";
import "/static/workspace_app/css/workspace-console-pane.css";
import "/static/shared/css/components/ai-setup-hub.css";
import "/static/shared/css/components/footer-collapse.css";
import "/static/shared/css/components/repo-monitor.css";
/* What just changed in the Files pane, and the AI's changes (operator 2026-12-21). */
import "/static/shared/css/components/file-change-feedback.css";
import "/static/shared/css/components/media-viewer.css";
import "/static/shared/css/components/context-zoom-indicator.css";
import "/static/shared/css/components/notification-center.css";
/* The immersive contract: an app asks for the whole screen (data-stx-immersive). */
import "/static/shared/css/components/host-immersive.css";
