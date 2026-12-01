import { createRouter, createWebHistory } from 'vue-router'

import FamilyCheckinView from '@/views/FamilyCheckinView.vue'
import Overview from '@/views/Overview.vue'
import WorkbenchView from '@/views/WorkbenchView.vue'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', name: 'overview', component: Overview },
    { path: '/family_checkin', name: 'family_checkin', component: FamilyCheckinView },
    { path: '/:moduleKey', name: 'module', component: WorkbenchView, props: true },
  ],
})

export default router
