<template>
  <div class="page-contents">
    <div class="toc">
      <ul>
        <li>
          <a href="#using-zoom-with-thunderbird-appointment">{{ $t('docs.zoom.title') }}</a>
          <ul>
            <li>
              <a href="#connecting-your-zoom-account">{{ $t('docs.zoom.connecting') }}</a>
            </li>
            <li>
              <a href="#disconnecting-your-zoom-account">{{ $t('docs.zoom.disconnecting') }}</a>
            </li>
            <li>
              <a href="#enabling-meeting-link-generation">{{ $t('docs.zoom.enabling') }}</a>
            </li>
            <li>
              <a href="#troubleshooting">{{ $t('docs.zoom.troubleshooting') }}</a>
            </li>
          </ul>
        </li>
      </ul>
    </div>
    <h1 id="using-zoom-with-thunderbird-appointment">{{ $t('docs.zoom.title') }}</h1>
    <i18n-t keypath="docs.zoom.intro" tag="p">
      <template #zoom
        ><a href="https://www.zoom.com/">{{ $t('heading.zoom') }}</a></template
      >
    </i18n-t>
    <h2 id="connecting-your-zoom-account">{{ $t('docs.zoom.connecting') }}</h2>
    <i18n-t keypath="docs.zoom.connectInstructions" tag="p">
      <template #connectedApplications>
        <router-link :to="{ name: 'settings', hash: '#connectedApplications' }">
          {{ $t('heading.connectedApplications') }}
        </router-link>
      </template>
      <template #videoMeeting>
        <code>{{ $t('label.videoMeeting') }}</code>
      </template>
      <template #connectZoom>
        <code>{{ $t('text.generateZoomMeetingHelpDisabled.link') }}</code>
      </template>
    </i18n-t>
    <i18n-t keypath="docs.zoom.connectConfirmation" tag="p">
      <template #videoMeeting>
        <code>{{ $t('label.videoMeeting') }}</code>
      </template>
    </i18n-t>
    <h2 id="disconnecting-your-zoom-account">{{ $t('docs.zoom.disconnecting') }}</h2>
    <p>{{ $t('docs.zoom.disconnectInstructions') }}</p>
    <ul>
      <i18n-t keypath="docs.zoom.disconnectButton" tag="li">
        <template #connectedApplications>
          <router-link :to="{ name: 'settings', hash: '#connectedApplications' }">
            {{ $t('heading.connectedApplications') }}
          </router-link>
        </template>
        <template #remove>
          <code>{{ $t('label.remove') }}</code>
        </template>
        <template #disconnect>
          <code>{{ $t('text.settings.connectedApplications.disconnect.zoom.confirm') }}</code>
        </template>
      </i18n-t>
      <li>{{ $t('docs.zoom.disconnectInZoom') }}</li>
      <li>{{ $t('docs.zoom.deleteAccount') }}</li>
    </ul>
    <p>{{ $t('docs.zoom.disconnectResult') }}</p>
    <h2 id="enabling-meeting-link-generation">{{ $t('docs.zoom.enabling') }}</h2>
    <p>{{ $t('docs.zoom.enableIntro') }}</p>
    <i18n-t keypath="docs.zoom.enableInstructions" tag="p">
      <template #availability>
        <router-link :to="{ name: 'availability' }">{{ $t('label.availability') }}</router-link>
      </template>
      <template #bookingPageDetails>
        <code>{{ $t('label.bookingPageDetails') }}</code>
      </template>
      <template #autoGenerateZoomLinks>
        <code>{{ $t('label.autogenerateZoomLinks') }}</code>
      </template>
      <template #saveChanges>
        <code>{{ $t('label.saveChanges') }}</code>
      </template>
    </i18n-t>
    <h2 id="troubleshooting">{{ $t('docs.zoom.troubleshooting') }}</h2>
    <i18n-t keypath="docs.zoom.troubleshootingInstructions" tag="p">
      <template #contact>
        <router-link :to="{ name: 'contact' }">
          {{ $t('docs.zoom.troubleshootingInstructionsContact') }}
        </router-link>
      </template>
    </i18n-t>
  </div>
</template>

<style scoped>
@import '@/assets/styles/custom-media.pcss';

.page-contents {
  padding: 0 1rem;

  @media (--md) {
    padding: 0 5rem;
  }

  @media (--lg) {
    display: flex;
    flex-direction: column;
    position: relative;
    max-width: 70%;
    margin-bottom: 10%;
  }
}

:deep {
  h1,
  h2,
  h3,
  h4 {
    color: var(--colour-ti-highlight);
  }
  h1 {
    padding-top: 2rem;
    padding-bottom: 2rem;
    font-size: 1.875rem;
    line-height: 2.25rem;
  }

  h2 {
    padding-top: 2rem;
    padding-bottom: 2rem;
    font-size: 1.5rem;
    line-height: 2rem;
  }

  h3 {
    padding-top: 1rem;
    padding-bottom: 1rem;
    font-size: 1.25rem;
    line-height: 1.75rem;
  }

  h4 {
    padding-top: 1rem;
    padding-bottom: 1rem;
    font-size: 1.125rem;
    line-height: 1.75rem;
  }

  p {
    padding-top: 0.5rem;
    padding-bottom: 0.5rem;
    line-height: 1.625;
  }

  a {
    text-decoration-line: underline;
  }

  .toc {
    @media (--lg) {
      display: flex;
      flex-direction: column;
      right: 5%;
      position: fixed;
      margin-top: 3%;
    }
  }

  .toc ul:first-child {
    font-weight: 600;
    margin-left: 0.5rem;
  }

  .toc ul ul {
    font-weight: 400;
    margin-top: 0.5rem;
    margin-left: 2rem;
    list-style: decimal;
  }
}
</style>
