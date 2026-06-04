import { createApp } from 'vue'
import {
  BriefcaseBusiness,
  Building2,
  GraduationCap,
  MapPin,
  MessageCircle,
  RefreshCw,
  Search,
  Send,
  SlidersHorizontal,
  Sparkles,
  X
} from 'lucide-vue-next'
import App from './App.vue'
import './styles.css'

const app = createApp(App)
for (const [name, icon] of Object.entries({
  BriefcaseBusiness,
  Building2,
  GraduationCap,
  MapPin,
  MessageCircle,
  RefreshCw,
  Search,
  Send,
  SlidersHorizontal,
  Sparkles,
  X
})) {
  app.component(name, icon)
}
app.mount('#app')
