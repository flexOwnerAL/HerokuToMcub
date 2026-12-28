# requires: Pillow
# meta developer: @H_SunMods && ported to mcub by @rootslop
# meta pic: https://r2.fakecrime.bio/uploads/47308ab9-6035-4e7d-bc96-6b58f864bb33.jpg
# meta banner: https://r2.fakecrime.bio/uploads/47308ab9-6035-4e7d-bc96-6b58f864bb33.jpg
# meta fhsdesc: Theme, Темы, Sunnex, SunnexGB, H_SunMods

# name: TgTheme
# author: @H_SunMods && ported to mcub by @rootslop
# version: 1.0.2
# description: Модуль который создает тг-тему по фото (нативный порт под MCUB)
"""
TgTheme — нативный MCUB-fork порт модуля @H_SunMods.

Android-тема (.attheme) по фото: палитра извлекается логикой
библиотеки оригинала (Assets/TgTheme/TgThemeLib.py, @SunnexGB),
встроенной в модуль, фото кладётся обоями темы (WPS/WPE).
Pillow импортируется лениво.

Команды (префикс свой, динамический):
  android [прозрачность 0-100] — создать тг-тему ответом на фото

Установка: отправить файл в Telegram и ответить на него ?iload
(префикс свой, динамический).
"""

from __future__ import annotations

import asyncio
import colorsys
import io
import logging
from typing import Any

from core.lib.loader.module_base import ModuleBase, command

logger = logging.getLogger(__name__)


def _ce(emoji_id: str, char: str) -> str:
    return f'<a href="tg://emoji?id={emoji_id}">{char}</a>'


# Премиум-эмодзи Material Expressive, реальные ID (href-форма).
_ERROR = _ce("5352826511328061481", "✖️")
_WARNING = _ce("5348171325124943057", "🔺")
_SPARKLE = _ce("5352775628850505976", "💫")
_CLOCK = _ce("5418384076090420168", "⏳")


# ----- генерация темы (адаптация TgThemeLib.py оригинала) -----
# Ключи .attheme сгруппированы по роли цвета, как в шаблоне оригинала:
# bg (с альфой прозрачности), text, accent, прозрачные и особые.
_BG_KEYS = (
    "actionBarActionModeDefault actionBarDefault actionBarDefaultSubmenuBackground "
    "avatar_text chats_actionIcon chats_archiveIcon chats_archiveText "
    "chats_mentionIcon chats_menuBackground chats_sentErrorIcon "
    "chats_unreadCounterText chats_verifiedCheck chat_attachAudioText "
    "chat_attachCheckBoxCheck chat_attachContactText chat_attachFileText "
    "chat_attachGalleryText chat_attachIcon chat_attachLocationText "
    "chat_attachPollText chat_botKeyboardButtonBackground "
    "chat_emojiPanelBackground chat_emojiSearchBackground chat_gifSaveHintText "
    "chat_goDownButton chat_goDownButtonCounter chat_inAudioProgress "
    "chat_inBubble chat_inContactIcon chat_inFileBackground chat_inFileProgress "
    "chat_mediaProgress chat_mediaTimeText chat_messagePanelBackground "
    "chat_messagePanelCancelInlineBot chat_messagePanelVoiceDuration "
    "chat_outBubble chat_outContactBackground chat_outFileBackground "
    "chat_previewDurationText chat_previewGameText chat_recordedVoicePlayPause "
    "chat_recordedVoiceProgressInner chat_sentErrorIcon chat_stickerNameText "
    "chat_stickerViaBotNameText chat_stickersHintPanel chat_topPanelBackground "
    "chat_unreadMessagesStartText checkboxCheck checkboxSquareCheck "
    "contacts_inviteText dialogBackground dialogBackgroundGray dialogCameraIcon "
    "dialogCheckboxSquareCheck dialogFloatingIcon dialogRoundCheckBoxCheck "
    "dialogScrollGlow dialogSearchBackground fastScrollText "
    "featuredStickers_buttonText groupcreate_spanBackground "
    "inappPlayerBackground location_sendLiveLocationIcon "
    "location_sendLiveLocationText location_sendLocationIcon "
    "location_sendLocationText passport_authorizeText picker_badgeText "
    "player_background player_progressBackground profile_actionIcon "
    "profile_verifiedCheck returnToCallText sharedMedia_linkPlaceholder "
    "sharedMedia_photoPlaceholder windowBackgroundCheckText "
    "windowBackgroundGray windowBackgroundWhite dialogBadgeText "
    "windowBackgroundWhiteRadius"
).split()

_TEXT_KEYS = (
    "actionBarActionModeDefaultIcon actionBarActionModeReactionText "
    "actionBarActionModeReactionDot actionBarDefaultIcon "
    "actionBarDefaultSubmenuItem actionBarDefaultSubmenuItemIcon "
    "actionBarDefaultSubmenuSeparator actionBarDefaultSubtitle "
    "actionBarDefaultTitle actionBarTabUnactiveText avatar_actionBarIconBlue "
    "avatar_backgroundInProfileBlue avatar_subtitleInProfileBlue "
    "bot_loadingIcon calls_callReceivedRedIcon changephoneinfo_image2 "
    "chats_date chats_menuItemCheck chats_menuItemIcon chats_menuItemText "
    "chats_menuPhone chats_menuPhoneCats chats_message chats_messageArchived "
    "chats_message_threeLines chats_muteIcon chats_name chats_nameArchived "
    "chats_pinnedIcon chats_sentClock chats_sentError chats_unreadCounterMuted "
    "chat_adminSelectedText chat_adminText chat_attachEmptyImage "
    "chat_attachPermissionImage chat_attachPermissionMark "
    "chat_attachPermissionText chat_attachUnactiveTab chat_emojiBottomPanelIcon "
    "chat_emojiPanelBackspace chat_emojiPanelEmptyText chat_emojiPanelIcon "
    "chat_emojiPanelStickerSetName chat_emojiPanelStickerSetNameIcon "
    "chat_emojiPanelTrendingDescription chat_emojiPanelTrendingTitle "
    "chat_emojiSearchIcon chat_goDownButtonIcon chat_inAudioCacheSeekbar "
    "chat_inAudioDurationSelectedText chat_inAudioDurationText "
    "chat_inAudioPerfomerSelectedText chat_inAudioPerfomerText "
    "chat_inAudioSeekbar chat_inAudioTitleText chat_inContactNameText "
    "chat_inContactPhoneSelectedText chat_inContactPhoneText chat_inDownCall "
    "chat_inFileInfoSelectedText chat_inFileInfoText chat_inFileNameText "
    "chat_inLoaderPhoto chat_inLocationIcon chat_inMediaIcon "
    "chat_inMediaIconSelected chat_inMenu chat_inMenuSelected "
    "chat_inPollWrongAnswer chat_inPreviewInstantText chat_inPsaNameText "
    "chat_inReactionButtonText chat_inReactionButtonTextSelected "
    "chat_inReplyMediaMessageSelectedText chat_inReplyMediaMessageText "
    "chat_inReplyMessageText chat_inSentClock chat_inSentClockSelected "
    "chat_inTimeSelectedText chat_inTimeText chat_inVenueInfoSelectedText "
    "chat_inVenueInfoText chat_inViews chat_inViewsSelected chat_inVoiceSeekbar "
    "chat_lockIcon chat_mediaInfoText chat_mediaLoaderPhotoIcon "
    "chat_mediaLoaderPhotoIconSelected chat_mediaMenu chat_mediaSentCheck "
    "chat_mediaSentClock chat_mediaViews chat_messagePanelHint "
    "chat_messagePanelIcons chat_messagePanelText chat_messagePanelVoiceDelete "
    "chat_messageTextIn chat_messageTextOut chat_muteIcon "
    "chat_outAdminSelectedText chat_outAdminText chat_outAudioCacheSeekbar "
    "chat_outAudioDurationSelectedText chat_outAudioDurationText "
    "chat_outAudioPerfomerSelectedText chat_outAudioPerfomerText "
    "chat_outAudioTitleText chat_outContactIcon chat_outContactNameText "
    "chat_outContactPhoneSelectedText chat_outContactPhoneText "
    "chat_outFileInfoSelectedText chat_outFileInfoText chat_outFileNameText "
    "chat_outForwardedNameText chat_outInstant chat_outInstantSelected "
    "chat_outLoader chat_outLoaderSelected chat_outLocationIcon chat_outMenu "
    "chat_outMenuSelected chat_outPollWrongAnswer chat_outPreviewInstantText "
    "chat_outPsaNameText chat_outReactionButtonText "
    "chat_outReactionButtonTextSelected chat_outReplyMediaMessageSelectedText "
    "chat_outReplyMediaMessageText chat_outReplyMessageText "
    "chat_outReplyNameText chat_outSentCheck chat_outSentCheckRead "
    "chat_outSentCheckReadSelected chat_outSentCheckSelected chat_outSentClock "
    "chat_outSentClockSelected chat_outSiteNameText "
    "chat_outTextSelectionCursor chat_outTimeSelectedText chat_outTimeText "
    "chat_outUpCall chat_outVenueInfoSelectedText chat_outVenueInfoText "
    "chat_outViaBotNameText chat_outViews chat_outViewsSelected "
    "chat_recordedVoiceDot chat_recordTime chat_recordVoiceCancel "
    "chat_replyPanelClose chat_searchPanelIcons chat_searchPanelText "
    "chat_secretChatStatusText chat_secretTimeText chat_sentError "
    "chat_serviceIcon chat_serviceText chat_stickerReplyMessageText "
    "chat_TextSelectionCursor chat_topPanelClose chat_topPanelMessage "
    "chat_unreadMessagesStartArrowIcon checkboxDisabled checkboxSquareDisabled "
    "checkboxSquareUnchecked color_red dialogCheckboxSquareDisabled "
    "dialogCheckboxSquareUnchecked dialogEmptyImage dialogEmptyText "
    "dialogGiftsTabText dialogGrayLine dialogIcon dialogInputField "
    "dialogRadioBackground dialogSearchHint dialogSearchIcon dialogSearchText "
    "dialogShadowLine dialogSwipeRemove dialogTextBlack dialogTextGray2 "
    "dialogTextGray3 dialogTextGray4 dialogTextHint "
    "dialog_inlineProgressBackground emptyListPlaceholder fastScrollInactive "
    "featuredStickers_removeButtonText files_folderIcon files_iconText "
    "fill_RedNormal fill_RedDark graySection groupcreate_hintText "
    "groupcreate_sectionText groupcreate_spanText inappPlayerClose "
    "inappPlayerPerformer inappPlayerTitle key_chat_messagePanelVoiceLock "
    "key_graySectionText key_player_progressCachedBackground key_sheet_other "
    "location_actionIcon picker_disabledButton player_actionBarItems "
    "player_actionBarSubtitle player_actionBarTitle player_button player_time "
    "profile_title radioBackground sessions_devicesImage "
    "sharedMedia_linkPlaceholderText stickers_menu stickers_menuSelector "
    "switch2Track switchTrack table_border text_RedBold text_RedRegular "
    "undo_cancelColor undo_infoColor voipgroup_actionBarItems "
    "voipgroup_lastSeenText voipgroup_lastSeenTextUnscrolled voipgroup_listeningText "
    "voipgroup_mutedByAdminIcon voipgroup_mutedIcon voipgroup_mutedIconUnscrolled "
    "voipgroup_nameText voipgroup_searchPlaceholder voipgroup_searchText "
    "voipgroup_speakingText windowBackgroundUnchecked "
    "windowBackgroundWhiteBlackText windowBackgroundWhiteGrayIcon "
    "windowBackgroundWhiteGrayText windowBackgroundWhiteGrayText2 "
    "windowBackgroundWhiteGrayText3 windowBackgroundWhiteGrayText4 "
    "windowBackgroundWhiteGrayText5 windowBackgroundWhiteGrayText6 "
    "windowBackgroundWhiteGrayText7 windowBackgroundWhiteGrayText8 "
    "windowBackgroundWhiteHintText windowBackgroundWhiteInputField "
    "dialogTextRed dialogTextRed2 dialogInputFieldText "
    "windowBackgroundWhiteRedText windowBackgroundWhiteRedText2 "
    "windowBackgroundWhiteRedText3 windowBackgroundWhiteRedText4 "
    "windowBackgroundWhiteRedText5 windowBackgroundWhiteRedText6 "
    "windowBackgroundWhiteGrayLine windowBackgroundGrayLine switchThumb"
).split()

_ACCENT_KEYS = (
    "actionBarActionModeDefaultSelector actionBarActionModeDefaultTop "
    "actionBarActionModeReaction actionBarBrowser actionBarDefaultArchived "
    "actionBarDefaultArchivedIcon actionBarDefaultArchivedSearch "
    "actionBarDefaultArchivedSelector actionBarDefaultArchivedTitle "
    "actionBarDefaultSearch actionBarDefaultSearchArchivedPlaceholder "
    "actionBarDefaultSearchPlaceholder actionBarDefaultSelector "
    "actionBarTabActiveText actionBarTabLine actionBarTabSelector "
    "actionBarWhiteSelector avatar_actionBarSelectorBlue "
    "avatar_backgroundActionBarBlue avatar_backgroundArchived "
    "avatar_backgroundArchivedHidden avatar_backgroundBlue avatar_backgroundCyan "
    "avatar_backgroundGreen avatar_backgroundOrange avatar_backgroundPink "
    "avatar_backgroundRed avatar_backgroundSaved avatar_backgroundViolet "
    "avatar_background2Blue avatar_background2Cyan avatar_background2Green "
    "avatar_background2Orange avatar_background2Pink avatar_background2Red "
    "avatar_background2Saved avatar_background2Violet avatar_nameInMessageBlue "
    "avatar_nameInMessageCyan avatar_nameInMessageGreen "
    "avatar_nameInMessageOrange avatar_nameInMessagePink "
    "avatar_nameInMessageRed avatar_nameInMessageViolet "
    "calls_callReceivedGreenIcon chats_actionBackground chats_actionMessage "
    "chats_actionPressedBackground chats_archiveBackground "
    "chats_archivePinBackground chats_archivePullDownBackground "
    "chats_archivePullDownBackgroundActive chats_attachMessage chats_draft "
    "chats_menuName chats_menuTopBackground chats_menuTopBackgroundCats "
    "chats_nameMessage chats_nameMessageArchived "
    "chats_nameMessageArchived_threeLines chats_nameMessage_threeLines "
    "chats_onlineCircle chats_secretIcon chats_secretName chats_sentCheck "
    "chats_sentReadCheck chats_tabUnreadActiveBackground "
    "chats_tabUnreadUnactiveBackground chats_unreadCounter "
    "chats_verifiedBackground chat_addContact chat_attachActiveTab "
    "chat_attachAudioBackground chat_attachCheckBoxBackground "
    "chat_attachContactBackground chat_attachFileBackground "
    "chat_attachGalleryBackground chat_attachLocationBackground "
    "chat_attachPollBackground chat_botButtonText "
    "chat_botKeyboardButtonBackgroundPressed chat_botKeyboardButtonText "
    "chat_botSwitchToInlineText chat_editMediaButton chat_emojiPanelIconSelected "
    "chat_emojiPanelNewTrending chat_emojiPanelShadowLine "
    "chat_emojiPanelStickerPackSelector chat_emojiPanelStickerPackSelectorLine "
    "chat_emojiPanelStickerSetNameHighlight chat_fieldOverlayText "
    "chat_gifSaveHintBackground chat_goDownButtonCounterBackground "
    "chat_inAudioSeekbarFill chat_inAudioSeekbarSelected "
    "chat_inAudioSelectedProgress chat_inContactBackground "
    "chat_inFileBackgroundSelected chat_inFileProgressSelected "
    "chat_inForwardedNameText chat_inInstant chat_inInstantSelected "
    "chat_inlineResultIcon chat_inLoader chat_inLoaderSelected "
    "chat_inLocationBackground chat_inPollCorrectAnswer chat_inPreviewLine "
    "chat_inReactionButtonBackground chat_inReplyLine chat_inReplyNameText "
    "chat_inSiteNameText chat_inViaBotNameText chat_inVoiceSeekbarFill "
    "chat_inVoiceSeekbarSelected chat_messageLinkIn chat_messageLinkOut "
    "chat_messagePanelCursor chat_messagePanelSend chat_messagePanelShadow "
    "chat_messagePanelVoiceBackground chat_messagePanelVoicePressed "
    "chat_outAudioProgress chat_outAudioSeekbar chat_outAudioSeekbarFill "
    "chat_outAudioSeekbarSelected chat_outAudioSelectedProgress noGradient "
    "noGradient2 noGradient3 chat_outBubbleGradientAnimated "
    "chat_outBubbleGradientSelectedOverlay chat_outFileBackgroundSelected "
    "chat_outFileProgress chat_outFileProgressSelected chat_outMediaIcon "
    "chat_outMediaIconSelected chat_outPollCorrectAnswer chat_outPreviewLine "
    "chat_outReplyLine chat_outVoiceSeekbar chat_outVoiceSeekbarFill "
    "chat_outVoiceSeekbarSelected chat_recordedVoiceBackground "
    "chat_recordedVoiceDarkerBackground chat_recordedVoiceProgress "
    "chat_replyPanelIcons chat_replyPanelLine chat_replyPanelName "
    "chat_serviceBackgroundSelected chat_serviceBackgroundSelector "
    "chat_serviceLink chat_status chat_stickerReplyLine "
    "chat_stickerReplyNameText chat_topPanelLine chat_topPanelTitle "
    "chat_unreadMessagesStartBackground checkbox checkboxSquareBackground "
    "color_blue color_green color_lightblue color_lightgreen color_orange "
    "color_purple color_yellow contacts_inviteBackground contextProgressInner1 "
    "contextProgressInner2 contextProgressInner3 contextProgressInner4 "
    "contextProgressOuter1 contextProgressOuter2 contextProgressOuter3 "
    "contextProgressOuter4 dialogButton dialogButtonSelector "
    "dialogCheckboxSquareBackground dialogFloatingButton "
    "dialogFloatingButtonPressed dialogGiftsBackground "
    "dialogInputFieldActivated dialogLineProgress dialogLineProgressBackground "
    "dialogRadioBackgroundChecked dialogReactionMentionBackground "
    "dialogRoundCheckBox dialogTextBlue dialogTextBlue2 dialogTextBlue4 "
    "dialogTextGray dialogTextLink dialogTopBackground dialog_inlineProgress "
    "dialog_liveLocationProgress fastScrollActive featuredStickers_addButton "
    "featuredStickers_addButtonPressed featuredStickers_addedIcon "
    "featuredStickers_buttonProgress featuredStickers_unread "
    "files_folderIconBackground gift_ribbon gift_ribbon_soldout "
    "groupcreate_cursor groupcreate_sectionShadow groupcreate_spanDelete "
    "inappPlayerPlayPause iv_ab_progress key_chat_messagePanelVoiceLockBackground "
    "key_sheet_scrollUp location_actionActiveIcon location_actionBackground "
    "location_actionPressedBackground location_liveLocationProgress "
    "location_placeLocationBackground location_sendLiveLocationBackground "
    "location_sendLocationBackground login_progressInner login_progressOuter "
    "passport_authorizeBackground passport_authorizeBackgroundSelected "
    "picker_badge picker_enabledButton player_actionBarSelector "
    "player_buttonActive player_progress premiumCoinGradient1 "
    "premiumCoinGradient2 premiumGradient0 premiumGradient1 premiumGradient2 "
    "premiumGradient3 premiumGradient4 premiumGradientBackground1 "
    "premiumGradientBackground2 premiumGradientBackground3 "
    "premiumGradientBackground4 premiumGradientBackgroundOverlay "
    "premiumGradientBottomSheet1 premiumGradientBottomSheet2 "
    "premiumGradientBottomSheet3 premiumStarGradient1 premiumStarGradient2 "
    "premiumStartSmallStarsColor premiumStartSmallStarsColor2 "
    "profile_actionBackground profile_actionPressedBackground "
    "profile_creatorIcon profile_status profile_tabSelectedLine "
    "profile_tabSelectedText profile_tabSelector profile_tabText "
    "profile_verifiedBackground progressCircle radioBackgroundChecked "
    "reactionStarSelector returnToCallBackground returnToCallMutedBackground "
    "sharedMedia_startStopLoadIcon statisticChartActiveLine "
    "statisticChartActivePickerChart statisticChartBackZoomColor "
    "statisticChartChevronColor statisticChartHintLine "
    "statisticChartInactivePickerChart statisticChartLineEmpty "
    "statisticChartLine_blue statisticChartLine_cyan statisticChartLine_golden "
    "statisticChartLine_green statisticChartLine_indigo "
    "statisticChartLine_lightblue statisticChartLine_lightgreen "
    "statisticChartLine_orange statisticChartLine_purple statisticChartLine_red "
    "statisticChartRipple statisticChartSignature "
    "statisticChartSignatureAlpha stories_circle_closeFriends1 "
    "stories_circle_closeFriends2 stories_circle_dialog1 "
    "stories_circle_dialog2 stories_circle1 stories_circle2 "
    "switch2TrackChecked switchTrackBlue switchTrackBlueChecked "
    "switchTrackBlueSelector switchTrackBlueSelectorChecked "
    "switchTrackBlueThumb switchTrackBlueThumbChecked switchTrackChecked "
    "table_background topics_unreadCounter topics_unreadCounterMuted "
    "voipgroup_actionBar voipgroup_actionBarItemsSelector "
    "voipgroup_actionBarUnscrolled voipgroup_checkMenu "
    "voipgroup_connectingProgress voipgroup_dialogBackground "
    "voipgroup_disabledButton voipgroup_disabledButtonActive "
    "voipgroup_disabledButtonActiveScrolled voipgroup_inviteMembersBackground "
    "voipgroup_leaveButton voipgroup_leaveButtonScrolled "
    "voipgroup_leaveCallMenu voipgroup_listSelector "
    "voipgroup_listViewBackground voipgroup_listViewBackgroundUnscrolled "
    "voipgroup_muteButton voipgroup_muteButton2 voipgroup_muteButton3 "
    "voipgroup_mutedByAdminGradient voipgroup_mutedByAdminGradient2 "
    "voipgroup_mutedByAdminGradient3 voipgroup_mutedByAdminMuteButton "
    "voipgroup_mutedByAdminMuteButtonDisabled voipgroup_overlayAlertGradientMuted "
    "voipgroup_overlayAlertGradientMuted2 voipgroup_overlayAlertGradientUnmuted "
    "voipgroup_overlayAlertGradientUnmuted2 voipgroup_overlayAlertMutedByAdmin "
    "voipgroup_overlayAlertMutedByAdmin2 voipgroup_overlayBlue1 "
    "voipgroup_overlayBlue2 voipgroup_overlayGreen1 voipgroup_overlayGreen2 "
    "voipgroup_rtmpButton voipgroup_scrollUp voipgroup_searchBackground "
    "voipgroup_soundButton voipgroup_soundButton2 voipgroup_soundButtonActive "
    "voipgroup_soundButtonActive2 voipgroup_soundButtonActive2Scrolled "
    "voipgroup_soundButtonActiveScrolled voipgroup_topPanelBlue1 "
    "voipgroup_topPanelBlue2 voipgroup_topPanelGray voipgroup_topPanelGreen1 "
    "voipgroup_topPanelGreen2 voipgroup_unmuteButton voipgroup_unmuteButton2 "
    "voipgroup_windowBackgroundWhiteInputField "
    "voipgroup_windowBackgroundWhiteInputFieldActivated "
    "windowBackgroundChecked windowBackgroundWhiteBlueButton "
    "windowBackgroundWhiteBlueHeader windowBackgroundWhiteBlueIcon "
    "windowBackgroundWhiteBlueText windowBackgroundWhiteBlueText2 "
    "windowBackgroundWhiteBlueText3 windowBackgroundWhiteBlueText4 "
    "windowBackgroundWhiteBlueText5 windowBackgroundWhiteBlueText6 "
    "windowBackgroundWhiteBlueText7 windowBackgroundWhiteGreenText "
    "windowBackgroundWhiteGreenText2 windowBackgroundWhiteInputFieldActivated "
    "windowBackgroundWhiteLinkText windowBackgroundWhiteValueText "
    "dialogTextBlue3 dialogBadgeBackground profile_adminIcon switchThumbChecked"
).split()

_TRANSPARENT_KEYS = (
    "chats_menuTopShadow chats_menuTopShadowCats chats_pinnedOverlay "
    "chats_tabletSelectedOverlay chat_attachPhotoBackground chat_inBubbleShadow "
    "chat_mediaLoaderPhoto chat_mediaLoaderPhotoSelected chat_outBubbleShadow "
    "dialogCardShadow iv_background iv_backgroundGray iv_navigationBackground "
    "key_chat_messagePanelVoiceLockShadow windowBackgroundGrayShadow "
    "chat_wallpaper chat_wallpaper_gradient_to key_chat_wallpaper_gradient_to2 "
    "key_chat_wallpaper_gradient_to3"
).split()


def _extract_colors(img, count=10, bg_lightness_floor=0.5,
                    text_lightness_cap=0.64, text_saturation_floor=0.55,
                    dark_text_lightness_floor=0.86,
                    dark_text_saturation_cap=0.18,
                    dark_accent_lightness_range=(0.5, 0.68)):
    from PIL import Image
    small = img.copy().convert("RGB")
    if max(small.size) > 200:
        scale = 200 / max(small.size)
        small = small.resize(
            (int(small.size[0] * scale), int(small.size[1] * scale)),
            Image.LANCZOS)
    buckets = {}
    for r, g, b in small.getdata():
        key = (r >> 4, g >> 4, b >> 4)
        if key not in buckets:
            buckets[key] = [r, g, b, 1]
        else:
            buckets[key][0] += r
            buckets[key][1] += g
            buckets[key][2] += b
            buckets[key][3] += 1
    sorted_buckets = sorted(buckets.values(), key=lambda b: b[3], reverse=True)
    top = [
        (rt // pc, gt // pc, bt // pc)
        for rt, gt, bt, pc in sorted_buckets[:count]
    ][:3]
    if not top:
        return ()
    while len(top) < 3:
        top.append(top[-1])
    bg_l = colorsys.rgb_to_hls(
        top[0][0] / 255, top[0][1] / 255, top[0][2] / 255)[1]
    is_dark_theme = bg_l <= bg_lightness_floor
    color_roles = ("bg", "text", "accent")
    adjusted = []
    for index, (r, g, b) in enumerate(top):
        role = color_roles[index] if index < len(color_roles) else "accent"
        h, l, s = colorsys.rgb_to_hls(r / 255, g / 255, b / 255)
        if role == "bg":
            l, s = (0.0, 0.0) if is_dark_theme else (1.0, 0.0)
        elif role == "text":
            if is_dark_theme:
                if l < dark_text_lightness_floor:
                    l = dark_text_lightness_floor
                if s > dark_text_saturation_cap:
                    s = dark_text_saturation_cap
            else:
                if l > text_lightness_cap:
                    l = text_lightness_cap
                if s < text_saturation_floor:
                    s = text_saturation_floor
        else:
            if is_dark_theme:
                lo, hi = dark_accent_lightness_range
                l = min(max(l, lo), hi)
                if s < text_saturation_floor:
                    s = text_saturation_floor
            else:
                if l > text_lightness_cap:
                    l = text_lightness_cap
                if s < text_saturation_floor:
                    s = text_saturation_floor
        r, g, b = colorsys.hls_to_rgb(h, l, s)
        adjusted.append((round(r * 255), round(g * 255), round(b * 255)))
    return tuple(
        f"{max(0, min(255, r)):02x}{max(0, min(255, g)):02x}"
        f"{max(0, min(255, b)):02x}"
        for r, g, b in adjusted)


def _blend(h1: str, h2: str, ratio: float = 0.15) -> str:
    r1, g1, b1 = int(h1[0:2], 16), int(h1[2:4], 16), int(h1[4:6], 16)
    r2, g2, b2 = int(h2[0:2], 16), int(h2[2:4], 16), int(h2[4:6], 16)
    return (f"{int(r1 * (1 - ratio) + r2 * ratio):02x}"
            f"{int(g1 * (1 - ratio) + g2 * ratio):02x}"
            f"{int(b1 * (1 - ratio) + b2 * ratio):02x}")


def _build_theme(bg_color: str, text_color: str, accent_color: str,
                 alpha: str = "ff") -> str:
    def tr(role: str, a: str) -> str:
        color = bg_color if role == "f" else \
            text_color if role == "t" else accent_color
        return f"#{a}{color}"
    dsel = f"#{alpha}{_blend(bg_color, accent_color, 0.25)}"
    lines = []
    for key in _BG_KEYS:
        lines.append(f"{key}={tr('f', alpha)}")
    for key in _TEXT_KEYS:
        lines.append(f"{key}=#{text_color}")
    for key in _ACCENT_KEYS:
        lines.append(f"{key}=#{accent_color}")
    for key in _TRANSPARENT_KEYS:
        lines.append(f"{key}=#00000000")
    for key in ("chat_BlurAlpha", "chat_BlurAlphaSlow"):
        lines.append(f"{key}=#be000000")
    for key in ("chat_inBubbleSelected", "chat_outBubbleSelected"):
        lines.append(f"{key}={dsel}")
    for key in ("chat_inTextSelectionHighlight", "chat_linkSelectBackground",
                "chat_outLinkSelectBackground",
                "chat_outTextSelectionHighlight", "dialogLinkSelection",
                "windowBackgroundWhiteLinkSelection"):
        lines.append(f"{key}={tr('p', '44')}")
    for key in ("chat_mediaTimeBackground",
                "chat_outReactionButtonBackground"):
        lines.append(f"{key}={tr('p', '88')}")
    for key in ("chat_selectedBackground", "chat_textSelectBackground"):
        lines.append(f"{key}={tr('p', '55')}")
    for key in ("chat_serviceBackground", "listSelectorSDK21",
                "undo_background"):
        lines.append(f"{key}={tr('f', '88')}")
    lines.append(f"divider={tr('f', '66')}")
    return "\n".join(lines) + "\n"


def _theme_wallpaper(img) -> bytes:
    from PIL import Image
    wall = img.copy().convert("RGB")
    if max(wall.size) > 1920:
        scale = 1920 / max(wall.size)
        wall = wall.resize(
            (int(wall.size[0] * scale), int(wall.size[1] * scale)),
            Image.LANCZOS)
    buf = io.BytesIO()
    wall.save(buf, format="JPEG", quality=100, optimize=True)
    return buf.getvalue()


def _process_photo(photo_bytes: bytes, alpha_hex: str = "ff") -> bytes:
    from PIL import Image
    img = Image.open(io.BytesIO(photo_bytes))
    img.load()
    bg, text, accent = _extract_colors(img)
    theme = _build_theme(bg, text, accent, alpha_hex)
    wallpaper = _theme_wallpaper(img)
    return theme.encode("utf-8") + b"\n\nWPS\n" + wallpaper + b"\nWPE\n"


class tgtheme(ModuleBase):
    name = "TgTheme"
    version = "1.0.1"
    author = "@H_SunMods && ported to mcub by @rootslop"
    description = {
        "ru": "Модуль который создает тг-тему по фото",
        "en": "Module that creates an android-theme from a photo",
    }

    _ui_texts = {
        "ru": {
            "cmd_android": "[прозрачность 0-100] — создать тг-тему ответом на фото",
            "no_photo": _WARNING + " <b>Ответьте на фото</b>",
            "no_lib": _ERROR + " <b>Библиотека не загружена (нужен Pillow)</b>",
            "processing": _CLOCK + " <b>Делаю тему...</b>",
            "error": _ERROR + " <b>Не получилось сделать тему</b>",
            "done": _SPARKLE + " <b>Тема готова</b> &lt;3",
        },
        "en": {
            "cmd_android": "[transparency 0-100] — create tg-theme in reply to a photo",
            "no_photo": _WARNING + " <b>Reply to a photo</b>",
            "no_lib": _ERROR + " <b>Library not loaded (Pillow required)</b>",
            "processing": _CLOCK + " <b>Making theme...</b>",
            "error": _ERROR + " <b>Failed to make the theme</b>",
            "done": _SPARKLE + " <b>Theme is ready</b> &lt;3",
        },
    }
    strings = _ui_texts  # MCUB descriptions; UI reads _ui_texts (self.strings is replaced by MCUB)

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)

    async def on_load(self) -> None:
        await super().on_load()

    # ---------- MCUB adapter ----------
    def _p(self) -> str:
        """Динамический префикс MCUB, в текстах не хардкодим."""
        try:
            return self.get_prefix() or "?"
        except Exception:
            kernel = getattr(self, "kernel", None)
            config = getattr(kernel, "config", {}) or {}
            if isinstance(config, dict) and config.get("command_prefix"):
                return str(config["command_prefix"])
            return getattr(kernel, "custom_prefix", "?") or "?"

    def _lang(self) -> str:
        for src in (getattr(self, "lang", None),
                    getattr(getattr(self, "kernel", None), "lang", None)):
            if isinstance(src, str) and src:
                return "en" if src.lower().startswith("en") else "ru"
        try:
            config = getattr(getattr(self, "kernel", None), "config", {}) or {}
            if isinstance(config, dict):
                for key in ("language", "lang", "locale"):
                    val = config.get(key)
                    if isinstance(val, str) and val:
                        return "en" if val.lower().startswith("en") else "ru"
        except Exception:
            pass
        return "ru"

    def _s(self, key: str) -> str:
        lang = self._lang()
        table = self._ui_texts.get(lang) or {}
        if key in table:
            return table[key]
        for fallback in ("ru", "en"):
            table = self._ui_texts.get(fallback) or {}
            if key in table:
                return table[key]
        return key

    @staticmethod
    def _msg(event):
        inner = getattr(event, "message", None)
        if inner is not None and not isinstance(inner, str) and hasattr(inner, "edit") and hasattr(inner, "id"):
            return inner
        return event

    def _args_raw(self, event) -> str:
        raw = getattr(event, "raw_text", None)
        if not raw:
            raw = getattr(self._msg(event), "raw_text", "") or ""
        if raw:
            parts = str(raw).split(maxsplit=1)
            return parts[1] if len(parts) > 1 else ""
        try:
            raw = self.args_raw(event)
            if raw is not None:
                return str(raw)
        except Exception:
            pass
        return ""

    async def _answer(self, event, text: str) -> None:
        try:
            await self.edit(event, text, as_html=True)
            return
        except Exception:
            pass
        message = self._msg(event)
        try:
            await message.edit(text, parse_mode="html", link_preview=False)
        except Exception:
            try:
                await message.reply(text, parse_mode="html", link_preview=False)
            except Exception:
                logger.warning("%s: answer failed", self.name)

    # ---------- command ----------
    @command("android",
             doc_ru="[прозрачность 0-100] — создать тг-тему ответом на фото",
             doc_en="[transparency 0-100] — create tg-theme in reply to a photo")
    async def cmd_android(self, event) -> None:
        try:
            from PIL import Image  # noqa: F401
        except Exception:
            await self._answer(event, self._s("no_lib"))
            return
        message = self._msg(event)
        args = self._args_raw(event).strip()
        transparency = 100
        if args.isdigit():
            transparency = max(0, min(100, int(args)))
        alpha = f"{int(transparency / 100 * 255):02x}"
        reply = None
        if getattr(message, "is_reply", False):
            reply = await message.get_reply_message()
        target = reply or message
        photo = None
        if getattr(target, "photo", None):
            photo = target.photo
        elif getattr(target, "document", None) and \
                str(getattr(target.document, "mime_type", "")).startswith("image/"):
            photo = target.document
        if photo is None:
            await self._answer(event, self._s("no_photo"))
            return
        await self._answer(event, self._s("processing"))
        try:
            photo_bytes = await self.client.download_media(photo, bytes)
            loop = asyncio.get_running_loop()
            theme_bytes = await loop.run_in_executor(
                None, _process_photo, photo_bytes, alpha)
            file = io.BytesIO(theme_bytes)
            file.name = "android.attheme"
            chat_id = getattr(event, "chat_id", None) or message.chat_id
            await self.client.send_file(
                chat_id, file, caption=self._s("done"), parse_mode="html",
                reply_to=getattr(target, "id", None))
            try:
                await message.delete()
            except Exception:
                pass
        except Exception:
            logger.exception("%s: theme creation failed", self.name)
            await self._answer(event, self._s("error"))
